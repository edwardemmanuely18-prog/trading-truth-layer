from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.data_governance_v2 import support_acquisition as dg_support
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
            raise AssertionError("Tests inject the platform record-path resolver.")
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


def test_dg04b_every_registered_support_relation_has_exactly_one_reader():
    expected = set()
    for code in registered_workspace_record_types():
        contract = get_adapter_contract_definition(code)
        assert contract is not None
        for relation in contract.relations:
            if relation.role == "SUPPORT":
                expected.add((code, relation.relation_name))
    assert set(dg_support._SOURCE_SUPPORT_READERS) == expected
    assert len(dg_support._SOURCE_SUPPORT_READERS) == 35
    assert all(reader.record_type_code == code for (code, _), reader in dg_support._SOURCE_SUPPORT_READERS.items())
    assert all(reader.source_relation == relation for (_, relation), reader in dg_support._SOURCE_SUPPORT_READERS.items())


def test_dg04b_all_support_queries_are_static_bounded_selects_with_bound_workspace():
    for key, reader in dg_support._SOURCE_SUPPORT_READERS.items():
        sql = str(reader.statement)
        normalized = re.sub(r"\s+", " ", sql).strip().upper()
        assert normalized.startswith("SELECT "), key
        assert ":WORKSPACE_ID" in normalized, key
        assert ":FETCH_LIMIT" in normalized and ":OFFSET" in normalized, key
        assert ";" not in sql, key
        assert "{" not in sql and "}" not in sql, key
        assert "TO_JSONB(SOURCE_ROW)" in normalized, key
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|DROP|ALTER|CREATE|GRANT|REVOKE)\b", normalized), key


def test_dg04b_every_support_projection_matches_its_registered_allowlist():
    for (code, relation_name), reader in dg_support._SOURCE_SUPPORT_READERS.items():
        contract = get_adapter_contract_definition(code)
        relation = next(item for item in contract.relations if item.relation_name == relation_name)
        sql = str(reader.statement)
        for field in relation.projection_fields:
            assert re.search(rf"\b{re.escape(field)}\b", sql, flags=re.IGNORECASE), (code, relation_name, field)


def test_dg04b_sensitive_payload_secret_and_free_text_fields_are_never_projected():
    forbidden = {
        "email", "token", "token_hash", "full_name", "membership_description",
        "permission_manifest_json", "permission_manifest_sha256", "reason",
        "review_reason", "remediation_notes", "decision_reason", "revocation_reason",
        "change_reason", "filename", "adapter_provider", "diagnostic_summary",
        "payload_json", "evidence_refs_json", "statement", "root_cause",
        "decision_impact", "action", "owner", "metadata_json", "event_payload",
        "input_observation_ids", "input_snapshot", "methodology_metadata",
        "relevance_basis", "dimension_codes", "observation_references",
        "environment_state_references", "context_payload", "title", "scope_json",
        "source_lineage_json", "artifact_metadata_json", "storage_key", "file_name",
        "renderer_json", "included_sections_json", "section_order_json",
        "snapshot_payload", "permitted_fields", "redacted_fields", "disclosure_payload",
        "recipient_reference_sha256", "token_sha256", "recipient_registration_id",
        "event_payload", "recipient_reference_sha256",
    }
    for key, reader in dg_support._SOURCE_SUPPORT_READERS.items():
        sql = str(reader.statement)
        for field in forbidden:
            assert not re.search(r"(?<![A-Za-z0-9_])" + re.escape(forbidden) + r"(?![A-Za-z0-9_])", sql, flags=re.IGNORECASE)


def test_dg04b_administration_profile_reads_exclude_global_profiles_and_follow_custom_profile_lineage():
    profiles = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", "workspace_access_profiles")].statement)
    versions = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", "workspace_access_profile_versions")].statement)
    grants = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", "workspace_access_profile_domain_grants")].statement)
    assert "profile_type = 'custom'" in profiles and "workspace_id = :workspace_id" in profiles
    assert "p.profile_type = 'custom'" in versions and "p.workspace_id = :workspace_id" in versions
    assert "v.id = g.profile_version_id" in grants
    assert "p.id = v.profile_id" in grants
    assert "p.profile_type = 'custom'" in grants and "p.workspace_id = :workspace_id" in grants
    assignments = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", "workspace_member_access_assignments")].statement)
    assert "pv.id = a.profile_version_id" in assignments
    assert "p.id = pv.profile_id" in assignments
    assert "p.profile_type = 'custom'" in assignments and "p.workspace_id = a.workspace_id" in assignments
    assert "a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL)" in assignments


def test_dg04b_iis_support_relations_keep_workspace_and_case_identity():
    events = str(dg_support._SOURCE_SUPPORT_READERS[("INVESTIGATION_CASE", "ttl_investigation_events_v2")].statement)
    findings = str(dg_support._SOURCE_SUPPORT_READERS[("INVESTIGATION_CASE", "ttl_investigation_findings_v2")].statement)
    remediation = str(dg_support._SOURCE_SUPPORT_READERS[("INVESTIGATION_CASE", "ttl_investigation_remediations_v2")].statement)
    evidence = str(dg_support._SOURCE_SUPPORT_READERS[("INVESTIGATION_PRESERVATION", "ttl_iis_evidence_links_v2")].statement)
    assert "c.workspace_id = e.workspace_id" in events
    assert "c.investigation_id = e.investigation_id" in events
    assert "INNER JOIN public.ttl_investigation_cases_v2 AS c" in events
    assert "e.investigation_id IS NOT NULL" in events
    assert "c.investigation_id = f.investigation_id" in findings
    assert "c.workspace_id = :workspace_id" in findings
    assert "c.investigation_id = r.investigation_id" in remediation
    assert "c.workspace_id = :workspace_id" in remediation
    assert "source_row.parent_workspace_id::text || ':' || source_row.investigation_id::text" in findings
    assert "source_row.parent_workspace_id::text || ':' || source_row.investigation_id::text" in remediation
    assert "to_jsonb(source_row) - 'parent_workspace_id'" in findings
    assert "to_jsonb(source_row) - 'parent_workspace_id'" in remediation
    assert "c.workspace_id = e.workspace_id" in evidence
    assert "c.investigation_id = e.investigation_id" in evidence


def test_dg04b_market_environment_support_uses_parent_batch_claim_and_workspace_provenance():
    results = str(dg_support._SOURCE_SUPPORT_READERS[("MARKET_ENVIRONMENT_RECORD", "market_environment_analytics_results")].statement)
    context = str(dg_support._SOURCE_SUPPORT_READERS[("MARKET_ENVIRONMENT_RECORD", "market_environment_claim_context_snapshots")].statement)
    audit = str(dg_support._SOURCE_SUPPORT_READERS[("MARKET_ENVIRONMENT_RECORD", "market_environment_audit_events")].statement)
    assert "b.id = r.batch_id" in results and "b.workspace_id = :workspace_id" in results
    assert "c.workspace_id = s.workspace_id" in context and "c.id = s.claim_id" in context
    assert "provenance_scope = 'WORKSPACE'" in audit and "workspace_id = :workspace_id" in audit


def test_dg04b_public_trust_support_uses_composite_workspace_publication_snapshot_hash_and_grant_joins():
    readers = {name: str(reader.statement) for (code, name), reader in dg_support._SOURCE_SUPPORT_READERS.items() if code == "PUBLIC_TRUST_RECORD"}
    assert len(readers) == 11
    assert "source_subject.workspace_id = r.workspace_id" in readers["ttl_ptl_subject_relationships_v2"]
    assert "target_subject.workspace_id = r.workspace_id" in readers["ttl_ptl_subject_relationships_v2"]
    assert "p.publication_version = s.publication_version" in readers["ttl_ptl_publication_snapshots_v2"]
    disclosure = readers["ttl_ptl_publication_disclosure_snapshots_v2"]
    assert "s.snapshot_id = d.source_snapshot_id" in disclosure
    assert "s.snapshot_sha256 = d.source_snapshot_sha256" in disclosure
    approval = readers["ttl_ptl_publication_approvals_v2"]
    assert "d.disclosure_sha256 = a.disclosure_sha256" in approval
    governance = readers["ttl_ptl_publication_governance_events_v2"]
    assert "d.publication_id = e.publication_id" in governance
    assert "g.publication_id = e.publication_id" in governance
    assert "g.disclosure_snapshot_id = e.disclosure_snapshot_id" in governance
    assert "g.disclosure_sha256 = d.disclosure_sha256" in governance
    grant = readers["ttl_ptl_recipient_grants_v2"]
    assert "d.disclosure_sha256 = g.disclosure_sha256" in grant
    access = readers["ttl_ptl_recipient_access_events_v2"]
    assert "g.publication_version = e.publication_version" in access
    assert "d.disclosure_sha256 = g.disclosure_sha256" in access


def test_dg04b_requires_verified_rls_pair_before_resolving_record_path_or_querying_support(monkeypatch):
    db = FakeSession(scope={"user_id": "41", "workspace_id": "99"})
    resolver_called = False

    def resolver(*args, **kwargs):
        nonlocal resolver_called
        resolver_called = True
        return _mapping("TRADING_RECORD")

    monkeypatch.setattr(dg_support, "resolve_workspace_record_path", resolver)
    with pytest.raises(dg_support.DataGovernanceSourceContextError, match="CONTEXT_MISMATCH"):
        dg_support.get_workspace_source_support_record_page(
            db, workspace_id=12, record_type_code="TRADING_RECORD", source_relation="import_batches"
        )
    assert resolver_called is False
    assert len(db.calls) == 1


def test_dg04b_returns_bounded_support_page_with_parent_key_without_writes(monkeypatch):
    db = FakeSession(records=[
        {
            "record_type_code": "TRADING_RECORD",
            "source_relation": "import_batches",
            "source_record_key": "22",
            "parent_record_key": "9",
            "record_metadata": {"id": 22, "workspace_id": 12, "ingestion_session_id": 9},
        },
        {
            "record_type_code": "TRADING_RECORD",
            "source_relation": "import_batches",
            "source_record_key": "21",
            "parent_record_key": None,
            "record_metadata": {"id": 21, "workspace_id": 12, "ingestion_session_id": None},
        },
    ])
    monkeypatch.setattr(dg_support, "resolve_workspace_record_path", lambda *a, **k: _mapping("TRADING_RECORD"))

    result = dg_support.get_workspace_source_support_record_page(
        db, workspace_id=12, record_type_code="trading_record", source_relation="IMPORT_BATCHES", page_size=1
    )

    assert result["source_acquisition_status"] == "SUPPORT_METADATA_ACQUIRED"
    assert result["source_relations_acquired"] == ["import_batches"]
    remaining = {item["source_relation"]: item["status"] for item in result["supporting_relations"]}
    assert remaining["import_jobs"] == "READER_AVAILABLE_NOT_QUERIED"
    assert remaining["ingestion_sessions"] == "READER_AVAILABLE_NOT_QUERIED"
    assert "import_batches" not in remaining
    assert result["source_relation_scope_mode"] == "DIRECT_WORKSPACE"
    assert result["activation_enabled"] is False
    assert result["automatic_disposition_enabled"] is False
    assert result["archival_execution_enabled"] is False
    assert len(result["records"]) == 1
    assert result["records"][0]["source_record_key"] == "22"
    assert result["records"][0]["parent_record_key"] == "9"
    assert result["page"] == {"offset": 0, "page_size": 1, "has_more": True, "next_offset": 1}
    assert db.calls[-1][1] == {"workspace_id": 12, "fetch_limit": 2, "offset": 0}
    assert db.commit_called is False and db.flush_called is False


def test_dg04b_provider_report_components_and_events_use_exact_aiv2_parent_scope():
    components = str(dg_support._SOURCE_SUPPORT_READERS[
        ("PROVIDER_REPORT", "ttl_artifact_integrity_components_v2")
    ].statement)
    events = str(dg_support._SOURCE_SUPPORT_READERS[
        ("PROVIDER_REPORT", "ttl_artifact_integrity_events_v2")
    ].statement)
    for sql in (components, events):
        assert "r.workspace_id = " in sql
        assert "r.artifact_id = " in sql
        assert "r.artifact_version = " in sql
        assert "r.producer_domain = 'PROVIDER_REPORTING'" in sql
        assert "r.producer_kind = 'RAW_PROVIDER_REPORT'" in sql
        assert "r.artifact_role = 'SOURCE_REPORT'" in sql
        assert "workspace_id = :workspace_id" in sql
        for forbidden in ("storage_key", "manifest_json", "producer_metadata_json",
                          "source_lineage_json", "component_path", "metadata_json",
                          "event_payload_json"):
            assert not re.search(r"(?<![A-Za-z0-9_])" + re.escape(forbidden) + r"(?![A-Za-z0-9_])", sql, flags=re.IGNORECASE)


def test_dg04b_provider_report_component_and_event_pages_are_workspace_scoped(monkeypatch):
    for relation, key in (
        ("ttl_artifact_integrity_components_v2", "component-1"),
        ("ttl_artifact_integrity_events_v2", "event-1"),
    ):
        db = FakeSession(records=[{
            "record_type_code": "PROVIDER_REPORT",
            "source_relation": relation,
            "source_record_key": key,
            "parent_record_key": "artifact-1:1",
            "record_metadata": {"workspace_id": 12, "artifact_id": "artifact-1", "artifact_version": 1},
        }])
        monkeypatch.setattr(
            dg_support, "resolve_workspace_record_path",
            lambda *a, **k: _mapping("PROVIDER_REPORT", status="PARTIAL_METADATA_ONLY"),
        )
        result = dg_support.get_workspace_source_support_record_page(
            db, workspace_id=12, record_type_code="PROVIDER_REPORT", source_relation=relation
        )
        assert result["source_acquisition_status"] == "SUPPORT_METADATA_ACQUIRED"
        assert result["source_relations_acquired"] == [relation]
        assert result["records"][0]["parent_record_key"] == "artifact-1:1"
        assert result["activation_enabled"] is False
        assert result["automatic_disposition_enabled"] is False
        assert result["archival_execution_enabled"] is False
        sql, params = db.calls[-1]
        assert "producer_domain = 'PROVIDER_REPORTING'" in sql
        assert params == {"workspace_id": 12, "fetch_limit": 51, "offset": 0}
        assert db.commit_called is False and db.flush_called is False


def test_dg04b_unregistered_relation_invalid_input_and_invalid_family_fail_before_source_query():
    db = FakeSession()
    with pytest.raises(LookupError, match="SUPPORT_RELATION_NOT_REGISTERED"):
        dg_support.get_workspace_source_support_record_page(
            db, workspace_id=12, record_type_code="TRADING_RECORD", source_relation="ucs_claims"
        )
    with pytest.raises(ValueError, match="source_relation"):
        dg_support.get_workspace_source_support_record_page(
            db, workspace_id=12, record_type_code="TRADING_RECORD", source_relation="x; DROP TABLE trades"
        )
    with pytest.raises(ValueError, match="page_size"):
        dg_support.get_workspace_source_support_record_page(
            db, workspace_id=12, record_type_code="TRADING_RECORD", source_relation="import_batches", page_size=101
        )
    assert len(db.calls) == 1  # RLS context verification only; no record/source query


def test_dg04b_route_exposes_only_data_governance_read_capability_and_bounded_query_params():
    source = (BACKEND_ROOT / "app/api/routes/workspace_settings_v2.py").read_text(encoding="utf-8-sig")
    route = source[source.index('def read_workspace_data_governance_support_records'):]
    assert '@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}/relations/{source_relation}")' in source
    assert "require_v2_capability_and_optional_mapped_entitlement(" in route
    assert "DATA_GOVERNANCE_READ" in route
    assert "page_size: int = Query(default=50, ge=1, le=100)" in route
    assert "offset: int = Query(default=0, ge=0, le=100000)" in route
    assert "get_workspace_source_support_record_page(" in route

def test_dg04b_admin_assignment_descendants_require_the_same_valid_parent_as_assignment_reader():
    relation_names = [
        "workspace_access_scope_assignments",
        "workspace_domain_access_grants",
        "workspace_elevated_permission_grants",
        "workspace_access_reviews",
        "workspace_founder_bootstraps_v2",
    ]
    for relation_name in relation_names:
        sql = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", relation_name)].statement)
        assert "workspace_access_profile_versions AS pv" in sql, relation_name
        assert "workspace_access_profiles AS p" in sql, relation_name
        assert "p.profile_type = 'custom'" in sql, relation_name
        assert "p.workspace_id = a.workspace_id" in sql, relation_name
        assert "a.membership_id IS NULL OR m.id IS NOT NULL" in sql, relation_name
        assert "a.invitation_id IS NULL OR i.id IS NOT NULL" in sql, relation_name
        assert "a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL)" in sql, relation_name
    reviews = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", "workspace_access_reviews")].statement)
    assert "r.assignment_id IS NULL OR a.id IS NOT NULL" in reviews
    bootstrap = str(dg_support._SOURCE_SUPPORT_READERS[("WORKSPACE_MEMBERSHIP", "workspace_founder_bootstraps_v2")].statement)
    assert "a.membership_id = m.id" in bootstrap
