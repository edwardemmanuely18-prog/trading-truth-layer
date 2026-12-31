from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.data_governance_v2 import source_acquisition as dg_source
from app.services.data_governance_v2.adapter_registry import (
    get_adapter_contract_definition,
    registered_workspace_record_types,
)


BACKEND_ROOT = Path(__file__).resolve().parents[2]


class MappingResult:
    def __init__(self, *, first=None, rows=None):
        self._first = first
        self._rows = list(rows or [])

    def mappings(self):
        return self

    def first(self):
        return self._first

    def all(self):
        return self._rows


class FakeSession:
    def __init__(self, *, scope=None, records=None):
        self.scope = scope or {"user_id": "41", "workspace_id": "12"}
        self.records = list(records or [])
        self.calls = []
        self.commit_called = False
        self.flush_called = False

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    def execute(self, statement, params=None):
        sql = str(statement)
        params = dict(params or {})
        self.calls.append((sql, params))
        if "current_setting('ttl.user_id'" in sql:
            return MappingResult(first=self.scope)
        if "ttl_dg_record_catalogue_v2" in sql:
            raise AssertionError("Tests inject the platform record-path resolver; do not query the catalogue here.")
        return MappingResult(rows=self.records)

    def commit(self):
        self.commit_called = True

    def flush(self):
        self.flush_called = True


def _mapping(code: str, *, status: str = "MAPPED_METADATA_ONLY", binding: str = "MATCH"):
    return {
        "schema_version": "1.0",
        "workspace_id": 12,
        "record_type_code": code,
        "catalogue_status": "ACTIVE_AND_EFFECTIVE",
        "classification_status": "UNCLASSIFIED",
        "classification_level": None,
        "sensitivity_level": None,
        "assignment_version": None,
        "source_mapping_status": status,
        "source_mapping_binding_status": binding,
        "record_path_status": "CLASSIFICATION_REQUIRED" if status == "MAPPED_METADATA_ONLY" else "SOURCE_MAPPING_DEFERRED",
        "activation_enabled": False,
        "catalogue_default_used": False,
    }


def test_dg04_root_readers_cover_every_registered_record_family():
    assert set(dg_source._SOURCE_ROOT_READERS) == set(registered_workspace_record_types())

    provider_report = dg_source._SOURCE_ROOT_READERS["PROVIDER_REPORT"]
    assert provider_report.source_relations == ("ttl_artifact_integrity_records_v2",)
    assert provider_report.record_type_code == "PROVIDER_REPORT"

    for code, reader in dg_source._SOURCE_ROOT_READERS.items():
        contract = get_adapter_contract_definition(code)
        assert contract is not None
        expected_root_relations = {
            relation.relation_name for relation in contract.relations if relation.role == "ROOT"
        }
        assert set(reader.source_relations) == expected_root_relations, code
        assert reader.record_type_code == code


def test_dg04_queries_are_static_selects_and_use_bound_workspace_scope():
    for code, reader in dg_source._SOURCE_ROOT_READERS.items():
        sql = str(reader.statement)
        normalized = re.sub(r"\s+", " ", sql).strip().upper()

        # CLAIM_SNAPSHOT deliberately uses read-only CTEs to combine immutable
        # revision metadata with legacy snapshot metadata. It is still one
        # bounded SELECT statement, but its projection aliases are intentionally
        # different from the ordinary source_row wrapper used by other readers.
        if code == "CLAIM_SNAPSHOT":
            assert normalized.startswith("WITH LATEST_REVISION AS ("), code
            assert "FROM PUBLIC.UCS_CLAIM_SNAPSHOT_REVISIONS" in normalized, code
            assert "FROM PUBLIC.UCS_CLAIM_SNAPSHOTS" in normalized, code
            assert "TO_JSONB(REVISION_METADATA)" in normalized, code
            assert "TO_JSONB(LEGACY_METADATA)" in normalized, code
            assert "UNION ALL" in normalized, code
        else:
            assert normalized.startswith("SELECT "), code
            assert "TO_JSONB(SOURCE_ROW)" in normalized, code

        assert ":WORKSPACE_ID" in normalized, code
        assert ":FETCH_LIMIT" in normalized and ":OFFSET" in normalized, code
        assert ";" not in sql, code
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|DROP|ALTER|CREATE)\b", normalized), code
        assert "{" not in sql and "}" not in sql, code


def test_dg04_every_root_projection_matches_the_registered_field_allowlist():
    for code, reader in dg_source._SOURCE_ROOT_READERS.items():
        contract = get_adapter_contract_definition(code)
        sql = str(reader.statement)
        for relation in (item for item in contract.relations if item.role == "ROOT"):
            for field in relation.projection_fields:
                assert re.search(rf"\b{re.escape(field)}\b", sql, flags=re.IGNORECASE), (
                    code, relation.relation_name, field
                )


def test_dg04_sensitive_columns_are_not_projected_from_workspace_or_provider_sources():
    forbidden = {
        "billing_email", "plan_code", "billing_status", "billing_provider",
        "stripe_customer_id", "stripe_subscription_id", "paddle_customer_id",
        "paddle_subscription_id", "configuration", "statistics", "account_id",
        "broker_account_id", "account_equity", "account_balance", "broker_server",
        "canonical_payload", "provenance_payload", "payload_json", "request_payload",
        "snapshot_payload", "old_state", "new_state", "filename",
    }
    for code, reader in dg_source._SOURCE_ROOT_READERS.items():
        sql = str(reader.statement).lower()
        forbidden_for_reader = set(forbidden)
        if code != "PROVIDER_REPORT":
            forbidden_for_reader.add("metadata_json")
        for field in forbidden_for_reader:
            assert not re.search(r"(?<![A-Za-z0-9_])" + re.escape(field) + r"(?![A-Za-z0-9_])", sql, flags=re.IGNORECASE)
        if code == "PROVIDER_REPORT":
            assert sql.count("r.producer_metadata_json ->>") == 2
            assert "as producer_metadata_json" not in sql


def test_dg04_special_root_scopes_preserve_identity_and_workspace_boundaries():
    cases = str(dg_source._SOURCE_ROOT_READERS["INVESTIGATION_CASE"].statement)
    assert "source_row.workspace_id::text || ':' || source_row.investigation_id::text" in cases
    preservation = str(dg_source._SOURCE_ROOT_READERS["INVESTIGATION_PRESERVATION"].statement)
    assert "investigation_case.workspace_id = preservation.workspace_id" in preservation
    assert "investigation_case.investigation_id = preservation.investigation_id" in preservation
    assert "evidence_link.workspace_id = preservation.workspace_id" in preservation
    assert "evidence_link.investigation_id = preservation.investigation_id" in preservation
    assert "evidence_link.evidence_link_id = preservation.evidence_link_id" in preservation
    snapshot = str(dg_source._SOURCE_ROOT_READERS["CLAIM_SNAPSHOT"].statement)
    assert "claim.workspace_id = snapshot.workspace_id" in snapshot
    assert "claim.id = snapshot.claim_id" in snapshot
    public_trust = str(dg_source._SOURCE_ROOT_READERS["PUBLIC_TRUST_RECORD"].statement)
    assert "subject.workspace_id = publication.workspace_id" in public_trust
    assert "subject.subject_id = publication.subject_id" in public_trust
    assert "source_row.workspace_id::text || ':' || source_row.subject_id::text" in public_trust
    assert "source_row.workspace_id::text || ':' || source_row.publication_id::text" in public_trust
    audit = str(dg_source._SOURCE_ROOT_READERS["WORKSPACE_AUDIT_EVENT"].statement)
    assert "provenance_scope = 'WORKSPACE'" in audit
    market = str(dg_source._SOURCE_ROOT_READERS["MARKET_ENVIRONMENT_RECORD"].statement)
    assert "requested_workspace_id IS NOT NULL" in market
    assert "requested_workspace_id = :workspace_id" in market
    membership = str(dg_source._SOURCE_ROOT_READERS["WORKSPACE_MEMBERSHIP"].statement)
    assert "WHERE workspace_id = :workspace_id" in membership
    assert "user_id = :" not in membership


def test_dg04_requires_verified_user_workspace_rls_pair_before_source_query(monkeypatch):
    db = FakeSession(scope={"user_id": "41", "workspace_id": "99"})
    resolver_called = False

    def resolver(*args, **kwargs):
        nonlocal resolver_called
        resolver_called = True
        return _mapping("TRADING_RECORD")

    monkeypatch.setattr(dg_source, "resolve_workspace_record_path", resolver)
    with pytest.raises(dg_source.DataGovernanceSourceContextError, match="CONTEXT_MISMATCH"):
        dg_source.get_workspace_source_record_page(
            db, workspace_id=12, record_type_code="TRADING_RECORD"
        )
    assert resolver_called is False
    assert len(db.calls) == 1


def test_dg04_returns_a_bounded_page_and_does_not_commit_or_flush(monkeypatch):
    db = FakeSession(records=[
        {
            "record_type_code": "TRADING_RECORD",
            "source_relation": "trades",
            "source_record_key": "102",
            "record_metadata": {"id": 102, "workspace_id": 12, "symbol": "XAUUSD"},
        },
        {
            "record_type_code": "TRADING_RECORD",
            "source_relation": "trades",
            "source_record_key": "101",
            "record_metadata": {"id": 101, "workspace_id": 12, "symbol": "EURUSD"},
        },
    ])
    monkeypatch.setattr(dg_source, "resolve_workspace_record_path", lambda *a, **k: _mapping("TRADING_RECORD"))

    result = dg_source.get_workspace_source_record_page(
        db, workspace_id=12, record_type_code="trading_record", page_size=1, offset=0
    )

    assert result["source_acquisition_status"] == "ROOT_METADATA_ACQUIRED"
    assert result["activation_enabled"] is False
    assert result["automatic_disposition_enabled"] is False
    assert result["archival_execution_enabled"] is False
    assert len(result["records"]) == 1
    assert result["records"][0]["source_record_key"] == "102"
    assert result["page"] == {"offset": 0, "page_size": 1, "has_more": True, "next_offset": 1}
    assert result["record_path"]["classification_status"] == "UNCLASSIFIED"
    assert result["record_path"]["catalogue_default_used"] is False
    assert result["supporting_relations"] == [
        {
            "source_relation": "import_batches",
            "status": "READER_AVAILABLE_NOT_QUERIED",
            "scope_rule": "workspace_id = authorized_workspace_id.",
        },
        {
            "source_relation": "import_jobs",
            "status": "READER_AVAILABLE_NOT_QUERIED",
            "scope_rule": "workspace_id = authorized_workspace_id.",
        },
        {
            "source_relation": "ingestion_sessions",
            "status": "READER_AVAILABLE_NOT_QUERIED",
            "scope_rule": "workspace_id = authorized_workspace_id.",
        },
    ]
    source_call = db.calls[-1]
    assert source_call[1] == {"workspace_id": 12, "fetch_limit": 2, "offset": 0}
    assert db.commit_called is False
    assert db.flush_called is False


def test_dg04_provider_report_reads_only_bound_aiv2_source_report_metadata(monkeypatch):
    db = FakeSession(records=[{
        "record_type_code": "PROVIDER_REPORT",
        "source_relation": "ttl_artifact_integrity_records_v2",
        "source_record_key": "artifact-1:1",
        "record_metadata": {
            "workspace_id": 12, "artifact_id": "artifact-1",
            "artifact_version": 1, "producer_domain": "PROVIDER_REPORTING",
            "producer_kind": "RAW_PROVIDER_REPORT", "artifact_role": "SOURCE_REPORT",
            "provider_id": "mt5", "report_id": "trade-history",
            "content_sha256": "a" * 64, "manifest_sha256": "b" * 64,
            "byte_length": 1024, "storage_immutable": True,
        },
    }])
    monkeypatch.setattr(
        dg_source, "resolve_workspace_record_path",
        lambda *a, **k: _mapping("PROVIDER_REPORT", status="PARTIAL_METADATA_ONLY"),
    )

    result = dg_source.get_workspace_source_record_page(
        db, workspace_id=12, record_type_code="PROVIDER_REPORT", page_size=10
    )

    assert result["source_acquisition_status"] == "ROOT_METADATA_ACQUIRED"
    assert result["source_relations_acquired"] == ["ttl_artifact_integrity_records_v2"]
    assert result["records"][0]["record_metadata"]["provider_id"] == "mt5"
    assert result["records"][0]["record_metadata"]["report_id"] == "trade-history"
    assert "producer_metadata_json" not in result["records"][0]["record_metadata"]
    assert result["activation_enabled"] is False
    assert result["archival_execution_enabled"] is False
    assert result["automatic_disposition_enabled"] is False
    sql, params = db.calls[-1]
    assert "producer_domain = 'PROVIDER_REPORTING'" in sql
    assert "producer_kind = 'RAW_PROVIDER_REPORT'" in sql
    assert "artifact_role = 'SOURCE_REPORT'" in sql
    assert "r.producer_metadata_json ->> 'provider_id'" in sql
    assert "r.producer_metadata_json ->> 'report_id'" in sql
    assert "workspace_id = :workspace_id" in sql
    assert params == {"workspace_id": 12, "fetch_limit": 11, "offset": 0}
    # Producer metadata is read only through two explicitly allowlisted scalar
    # extractions. The raw JSON object must never be projected or returned.
    assert sql.count("r.producer_metadata_json ->>") == 2
    assert "AS producer_metadata_json" not in sql
    for forbidden in ("storage_key", "manifest_json", "manifest_signature_base64",
                      "source_lineage_json"):
        assert not re.search(r"(?<![A-Za-z0-9_])" + re.escape(forbidden) + r"(?![A-Za-z0-9_])", sql, flags=re.IGNORECASE)
    assert db.commit_called is False and db.flush_called is False


def test_dg04_unregistered_and_invalid_requests_fail_before_source_query():
    db = FakeSession()
    with pytest.raises(LookupError, match="NOT_REGISTERED"):
        dg_source.get_workspace_source_record_page(
            db, workspace_id=12, record_type_code="NOT_A_REAL_RECORD"
        )
    with pytest.raises(ValueError, match="page_size"):
        dg_source.get_workspace_source_record_page(
            db, workspace_id=12, record_type_code="TRADING_RECORD", page_size=101
        )
    with pytest.raises(ValueError, match="workspace_id"):
        dg_source.get_workspace_source_record_page(
            db, workspace_id=True, record_type_code="TRADING_RECORD"
        )


def test_dg04_route_exposes_only_data_governance_read_capability_and_bounded_query_params():
    route_path = BACKEND_ROOT / "app/api/routes/workspace_settings_v2.py"
    source = route_path.read_text(encoding="utf-8-sig")
    assert '@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}")' in source
    assert "require_v2_capability_and_optional_mapped_entitlement(\n            DATA_GOVERNANCE_READ" in source
    assert "page_size: int = Query(default=50, ge=1, le=100)" in source
    assert "offset: int = Query(default=0, ge=0, le=100000)" in source
    assert "get_workspace_source_record_page(" in source
    assert "with_workspace_rls_context" not in source[source.index("def read_workspace_data_governance_source_records"):]
    # The canonical V2 dependency above establishes the verified pair and sets RLS
    # transaction context; service code independently checks that same pair.
