import pytest

from app.services.investigation_center_v2.integrations.evidence_registry import EvidenceRegistryAdapter


def _record(evidence_type="BANK_STATEMENT"):
    return {
        "canonical_evidence_id": "ttl-evidence:canonical-001",
        "workspace_id": 7,
        "evidence_type": evidence_type,
        "evidence_version": 2,
        "evidence_hash": "a" * 64,
        "lifecycle": "REGISTERED",
        "registered_at": "2026-11-17T10:00:00Z",
        "provider": {
            "provider_name": "Example Institution",
            "provider_platform": "Institutional API",
            "broker_server": "Example Server",
            "broker_account_id": "SENSITIVE-ACCOUNT-001",
            "broker_account_name": "Sensitive account name",
        },
        "metadata": {"private_metadata": "must not leave the server"},
        "canonical_payload": {"private_payload": "must not leave the server"},
        "provenance_payload": {"private_provenance": "must not leave the server"},
    }


def test_registry_search_returns_only_safe_canonical_identity_fields():
    record = _record()
    adapter = EvidenceRegistryAdapter(
        lookup=lambda workspace_id, canonical_id: record if workspace_id == 7 and canonical_id == record["canonical_evidence_id"] else None,
        search=lambda workspace_id, query: [record],
    )

    results = adapter.search_candidates(workspace_id=7, query="example")

    assert len(results) == 1
    result = results[0]
    assert result["canonical_evidence_id"] == "ttl-evidence:canonical-001"
    assert result["evidence_type"] == "BANK_STATEMENT"
    assert result["evidence_version"] == 2
    assert result["provider_name"] == "Example Institution"
    assert set(result) == {
        "canonical_evidence_id", "evidence_type", "evidence_version",
        "lifecycle", "registered_at", "provider_name",
        "provider_platform", "broker_server",
    }
    serialized = str(result)
    assert "SENSITIVE-ACCOUNT-001" not in serialized
    assert "private_payload" not in serialized
    assert "private_provenance" not in serialized
    assert "private_metadata" not in serialized


def test_registry_search_is_workspace_scoped_and_type_filtered():
    records = [_record("BANK_STATEMENT"), {**_record("SOURCE_METRIC"), "canonical_evidence_id": "ttl-evidence:metric-001"}]
    foreign = {**_record("SOURCE_METRIC"), "workspace_id": 8, "canonical_evidence_id": "ttl-evidence:foreign-001"}
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda workspace_id, query: [*records, foreign],
    )
    results = adapter.search_candidates(workspace_id=7, query="source", evidence_type="SOURCE_METRIC")

    assert [item["canonical_evidence_id"] for item in results] == ["ttl-evidence:metric-001"]


def test_registry_search_rejects_short_queries_and_invalid_limits():
    adapter = EvidenceRegistryAdapter(lookup=lambda *_: _record(), search=lambda *_: [_record()])
    with pytest.raises(ValueError, match="2 to 120"):
        adapter.search_candidates(workspace_id=7, query="x")
    with pytest.raises(ValueError, match="between 1 and 25"):
        adapter.search_candidates(workspace_id=7, query="valid", limit=26)


def test_registry_search_excludes_type_before_limit_and_omits_archived_records():
    metric = _record("SOURCE_METRIC")
    metric["canonical_evidence_id"] = "ttl-evidence:metric-001"
    archived = _record("BANK_STATEMENT")
    archived["canonical_evidence_id"] = "ttl-evidence:archived-001"
    archived["lifecycle"] = "ARCHIVED"
    active = _record("BANK_STATEMENT")
    active["canonical_evidence_id"] = "ttl-evidence:active-001"

    records = [metric, archived, active]
    def lookup(workspace_id, canonical_id):
        return next((item for item in records if item["canonical_evidence_id"] == canonical_id and item["workspace_id"] == workspace_id), None)

    adapter = EvidenceRegistryAdapter(lookup=lookup, search=lambda *_: records)
    results = adapter.search_candidates(
        workspace_id=7, query="example", exclude_evidence_type="SOURCE_METRIC", limit=1,
    )
    assert [item["canonical_evidence_id"] for item in results] == ["ttl-evidence:active-001"]


def test_registry_search_rejects_conflicting_type_filters():
    adapter = EvidenceRegistryAdapter(lookup=lambda *_: _record(), search=lambda *_: [_record()])
    with pytest.raises(ValueError, match="cannot be the same"):
        adapter.search_candidates(
            workspace_id=7, query="valid", evidence_type="SOURCE_METRIC",
            exclude_evidence_type="SOURCE_METRIC",
        )
