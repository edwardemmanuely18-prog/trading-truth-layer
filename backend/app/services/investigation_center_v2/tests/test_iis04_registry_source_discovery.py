from contextlib import contextmanager
from types import SimpleNamespace
import sys
import types

import pytest

from app.services.investigation_center_v2.integrations import evidence_registry as registry_module
from app.services.investigation_center_v2.integrations.evidence_registry import EvidenceRegistryAdapter


def _record(
    canonical_id="CE-ACCOUNT-001",
    evidence_type="BANK_STATEMENT",
    *,
    account_id="ACCOUNT-PRIVATE-001",
    account_name="Primary Trading Account",
    metadata=None,
    canonical_payload=None,
    provenance=None,
    lifecycle="REGISTERED",
    workspace_id=7,
):
    return {
        "canonical_evidence_id": canonical_id,
        "workspace_id": workspace_id,
        "provider_id": "provider-1",
        "evidence_type": evidence_type,
        "evidence_version": 2,
        "evidence_hash": "a" * 64,
        "lifecycle": lifecycle,
        "registered_at": "2026-11-17T10:00:00Z",
        "provider": {
            "provider_name": "Example Broker",
            "provider_platform": "MT5",
            "broker_server": "Demo Server",
            "broker_account_id": account_id,
            "broker_account_name": account_name,
        },
        "metadata": metadata or {},
        "canonical_payload": canonical_payload or {},
        "provenance_payload": provenance or {},
    }


def _requirement():
    return {
        "evidence_family": "Account activity",
        "record_types_json": ["Statement", "Transaction history"],
        "required_fields_json": ["Transaction date", "Amount", "Currency"],
        "scope_json": {
            "included_subjects": [{"subject_id": "SUBJECT-001", "name": "Example Client"}],
            "jurisdictions": ["Tanzania"],
            "time_window": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-12-31T23:59:59Z"},
        },
    }


def _adapter(records, *, parent_catalogue=None):
    by_id = {record["canonical_evidence_id"]: record for record in records}
    return EvidenceRegistryAdapter(
        lookup=lambda workspace_id, canonical_id: (
            by_id.get(canonical_id)
            if by_id.get(canonical_id) and by_id[canonical_id]["workspace_id"] == workspace_id
            else None
        ),
        search=lambda workspace_id, query: [record for record in records if record["workspace_id"] == workspace_id],
        source_parent_catalogue=parent_catalogue,
    )


def test_exact_canonical_id_uses_direct_lookup_without_text_search():
    record = _record(metadata={"evidence_summary": "Account activity statement"})
    adapter = EvidenceRegistryAdapter(
        lookup=lambda workspace_id, canonical_id: record if workspace_id == 7 and canonical_id == record["canonical_evidence_id"] else None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("exact ID must not depend on text search")),
    )

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        query=record["canonical_evidence_id"],
        source_category="ALL",
    )

    assert result["exact_id_status"] == "FOUND"
    assert [item["canonical_evidence_id"] for item in result["records"]] == [record["canonical_evidence_id"]]



def test_exact_canonical_id_lookup_is_case_tolerant_without_text_search():
    canonical_id = "CE-FF47DB7B45F14A90AE7B554A804F67B6"
    record = _record(canonical_id=canonical_id)
    adapter = EvidenceRegistryAdapter(
        lookup=lambda workspace_id, candidate_id: record if workspace_id == 7 and candidate_id == canonical_id else None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("exact ID must not depend on text search")),
    )

    result = adapter.search_discovery_candidates(workspace_id=7, query=canonical_id.lower())

    assert result["exact_id_status"] == "FOUND"
    assert result["records"][0]["canonical_evidence_id"] == canonical_id


def test_broker_report_parent_sources_come_from_authoritative_reporting_catalogue():
    first = _record(
        canonical_id="CE-REPORT-001",
        evidence_type="BROKER_REPORT",
        metadata={"reporting_connection_id": "REPORT-CONNECTION-1", "report_id": "MONTHLY_ACTIVITY"},
    )
    second = _record(
        canonical_id="CE-REPORT-002",
        evidence_type="BROKER_REPORT_ATTACHMENT",
        metadata={"reporting_connection_id": "REPORT-CONNECTION-1", "report_id": "MONTHLY_ACTIVITY"},
    )
    third = _record(
        canonical_id="CE-REPORT-003",
        evidence_type="BROKER_REPORT",
        metadata={"reporting_connection_id": "REPORT-CONNECTION-2", "report_id": "QUARTERLY_ACTIVITY"},
    )
    catalogue = lambda workspace_id, category: [
        {"source_category": "BROKER_REPORTS", "parent_key": ["reporting_connection", "REPORT-CONNECTION-1"],
         "label": "Example Broker · Reporting connection 1", "provider_name": "Example Broker",
         "match": {"reporting_connection_id": "REPORT-CONNECTION-1", "provider_connection_id": "PC-1"}},
        {"source_category": "BROKER_REPORTS", "parent_key": ["reporting_connection", "REPORT-CONNECTION-2"],
         "label": "Example Broker · Reporting connection 2", "provider_name": "Example Broker",
         "match": {"reporting_connection_id": "REPORT-CONNECTION-2", "provider_connection_id": "PC-2"}},
    ]
    adapter = _adapter([first, second, third], parent_catalogue=catalogue)

    parents = adapter.list_source_parents(workspace_id=7, source_category="BROKER_REPORTS")

    assert len(parents) == 2
    assert all(item["record_count"] is None for item in parents)
    assert "REPORT-CONNECTION" not in str(parents)

    grouped = next(item for item in parents if "Reporting connection 1" in item["label"])
    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="BROKER_REPORTS",
        parent_source_ref=grouped["parent_ref"],
    )
    assert {item["canonical_evidence_id"] for item in result["records"]} == {"CE-REPORT-001", "CE-REPORT-002"}

def test_exact_canonical_id_reports_ineligible_record_separately():
    archived = _record(lifecycle="ARCHIVED")
    adapter = EvidenceRegistryAdapter(
        lookup=lambda workspace_id, canonical_id: archived if workspace_id == 7 and canonical_id == archived["canonical_evidence_id"] else None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("exact ID must not depend on text search")),
    )

    result = adapter.search_discovery_candidates(workspace_id=7, query=archived["canonical_evidence_id"])

    assert result["records"] == []
    assert result["exact_id_status"] == "FOUND_BUT_NOT_ELIGIBLE"
    assert "Archived" in result["exact_id_message"]


def test_broker_account_parent_sources_are_independent_of_registry_rows_and_hide_private_ids():
    first = _record(
        canonical_id="CE-ACCOUNT-001",
        metadata={"evidence_summary": "Monthly account statement", "provider_connection_id": "PC-PRIMARY"},
    )
    second = _record(
        canonical_id="CE-ACCOUNT-002",
        evidence_type="TRANSACTION_HISTORY",
        metadata={"evidence_summary": "Account transaction history", "provider_connection_id": "PC-PRIMARY"},
    )
    other = _record(
        canonical_id="CE-ACCOUNT-OTHER",
        account_id="ACCOUNT-PRIVATE-002",
        account_name="Secondary Trading Account",
        evidence_type="TRANSACTION_HISTORY",
        metadata={"provider_connection_id": "PC-SECONDARY"},
    )
    catalogue = lambda workspace_id, category: [
        {"source_category": "BROKER_ACCOUNTS", "parent_key": ["provider_connection", "PC-PRIMARY"],
         "label": "Example Broker · Primary Trading Account · MT5", "provider_name": "Example Broker",
         "match": {"provider_connection_id": "PC-PRIMARY", "broker_account_id": "ACCOUNT-PRIVATE-001", "broker_server": "Demo Server"}},
        {"source_category": "BROKER_ACCOUNTS", "parent_key": ["provider_connection", "PC-SECONDARY"],
         "label": "Example Broker · Secondary Trading Account · MT5", "provider_name": "Example Broker",
         "match": {"provider_connection_id": "PC-SECONDARY", "broker_account_id": "ACCOUNT-PRIVATE-002", "broker_server": "Demo Server"}},
        {"source_category": "BROKER_ACCOUNTS", "parent_key": ["provider_connection", "PC-EMPTY"],
         "label": "Example Broker · Third Account · MT5", "provider_name": "Example Broker",
         "match": {"provider_connection_id": "PC-EMPTY", "broker_account_id": "ACCOUNT-PRIVATE-003", "broker_server": "Demo Server"}},
    ]
    adapter = _adapter([first, second, other], parent_catalogue=catalogue)

    parents = adapter.list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")

    assert len(parents) == 3
    assert all(item["record_count"] is None for item in parents)
    serialized = str(parents)
    for private_value in ("ACCOUNT-PRIVATE-001", "ACCOUNT-PRIVATE-002", "ACCOUNT-PRIVATE-003", "PC-PRIMARY", "PC-SECONDARY"):
        assert private_value not in serialized

    primary = next(option for option in parents if "Primary Trading Account" in option["label"])
    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="BROKER_ACCOUNTS",
        parent_source_ref=primary["parent_ref"],
    )

    assert {item["canonical_evidence_id"] for item in result["records"]} == {"CE-ACCOUNT-001", "CE-ACCOUNT-002"}



def test_iec_parent_sources_come_from_authoritative_topology_even_without_registry_evidence():
    record = _record(
        canonical_id="CE-IEC-001",
        evidence_type="INSTITUTIONAL_STATEMENT",
        metadata={
            "institutional_profile_id": "INTERNAL-PROFILE-PRIVATE",
            "source_node_id": "INTERNAL-NODE-PRIVATE",
            "institutional_source_connection_id": "INTERNAL-CONNECTION-PRIVATE",
            "institutional_source_system_name": "Institutional Custody System",
        },
    )
    empty_parent = {
        "source_category": "IEC",
        "parent_key": ["iec_system_connection", "PROFILE-EMPTY", "NODE-EMPTY", "CONNECTION-EMPTY"],
        "label": "Example Institution · Treasury Node · Treasury API",
        "provider_name": "Example Institution",
        "match": {"institutional_profile_id": "PROFILE-EMPTY", "source_node_id": "NODE-EMPTY", "psc_id": "PSC-EMPTY", "system_connection_id": "CONNECTION-EMPTY"},
    }
    record_parent = {
        "source_category": "IEC",
        "parent_key": ["iec_system_connection", "INTERNAL-PROFILE-PRIVATE", "INTERNAL-NODE-PRIVATE", "INTERNAL-CONNECTION-PRIVATE"],
        "label": "Example Institution · Custody Node · Institutional Custody System",
        "provider_name": "Example Institution",
        "match": {"institutional_profile_id": "INTERNAL-PROFILE-PRIVATE", "source_node_id": "INTERNAL-NODE-PRIVATE", "psc_id": "PSC-PRIVATE", "system_connection_id": "INTERNAL-CONNECTION-PRIVATE"},
    }
    adapter = _adapter([record], parent_catalogue=lambda workspace_id, category: [empty_parent, record_parent])

    parents = adapter.list_source_parents(workspace_id=7, source_category="IEC")
    assert len(parents) == 2
    assert all(item["record_count"] is None for item in parents)
    assert "INTERNAL-PROFILE-PRIVATE" not in str(parents)
    assert "INTERNAL-NODE-PRIVATE" not in str(parents)
    assert "INTERNAL-CONNECTION-PRIVATE" not in str(parents)

    selected = next(item for item in parents if "Custody Node" in item["label"])
    result = adapter.search_discovery_candidates(
        workspace_id=7, source_category="IEC", parent_source_ref=selected["parent_ref"]
    )
    assert [item["canonical_evidence_id"] for item in result["records"]] == ["CE-IEC-001"]

def test_requirement_relevance_filters_clear_mismatches_and_explains_match():
    relevant = _record(
        canonical_id="CE-RELEVANT-001",
        evidence_type="BANK_STATEMENT",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement covering the approved investigation period",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
            "subject_name": "Example Client",
            "jurisdiction": "Tanzania",
        },
        canonical_payload={
            "statement": {
                "transactions": [
                    {"transaction_date": "2026-03-02", "amount": 100.0, "currency": "USD"}
                ]
            }
        },
    )
    unrelated = _record(
        canonical_id="CE-UNRELATED-001",
        evidence_type="MARKET_QUOTE",
        metadata={
            "evidence_family": "MARKET_PRICE",
            "evidence_summary": "Daily instrument close prices",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
        },
        canonical_payload={"quotes": [{"instrument": "XAUUSD", "close": 3000.0}]},
    )
    outside_period = _record(
        canonical_id="CE-OUTSIDE-PERIOD-001",
        evidence_type="BANK_STATEMENT",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement outside the investigation period",
            "period_start": "2024-01-01",
            "period_end": "2024-01-31",
        },
    )
    adapter = _adapter([relevant, unrelated, outside_period])

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=_requirement(),
    )

    assert [item["canonical_evidence_id"] for item in result["records"]] == ["CE-RELEVANT-001"]
    candidate = result["records"][0]
    assert candidate["relevance_state"] == "STRONG_MATCH"
    assert any("evidence family" in reason.lower() for reason in candidate["relevance_reasons"])
    assert any("available field metadata" in reason.lower() for reason in candidate["relevance_reasons"])


def test_missing_relevance_metadata_is_explicitly_insufficient_and_remains_selectable():
    sparse = _record(
        canonical_id="CE-SPARSE-001",
        evidence_type="DOCUMENT",
        metadata={"registered_source": "Imported document"},
    )
    adapter = _adapter([sparse])

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=_requirement(),
    )

    assert len(result["records"]) == 1
    assert result["records"][0]["relevance_state"] == "INSUFFICIENT_METADATA"
    assert result["records"][0]["can_select"] is True
    assert result["records"][0]["relevance_assessment"]["methodology_version"] == "IIS-ERM-1.0.0"


def test_recursive_registry_metadata_search_finds_nested_terms():
    nested = _record(
        canonical_id="CE-NESTED-001",
        metadata={"source_context": {"reporting": {"category": "Account activity", "report": "Monthly statement"}}},
    )
    adapter = _adapter([nested])

    result = adapter.search_discovery_candidates(workspace_id=7, query="Account activity")

    assert [item["canonical_evidence_id"] for item in result["records"]] == ["CE-NESTED-001"]


def test_registry_discovery_remains_workspace_scoped():
    local = _record(canonical_id="CE-LOCAL-001")
    foreign = _record(canonical_id="CE-FOREIGN-001", workspace_id=8)
    adapter = _adapter([local, foreign])

    result = adapter.search_discovery_candidates(workspace_id=7, source_category="ALL")

    assert [item["canonical_evidence_id"] for item in result["records"]] == ["CE-LOCAL-001"]


# Request-scoped RLS propagation and fail-closed regressions.
def test_registry_exact_lookup_runs_inside_verified_request_workspace_scope(monkeypatch):
    calls = []
    db = object()

    @contextmanager
    def scope(session, *, workspace_id):
        calls.append((session, workspace_id))
        yield {"user_id": "authenticated-user", "workspace_id": str(workspace_id)}

    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    record = {**_record(), "canonical_evidence_id": "CE-RLS-001"}
    adapter = EvidenceRegistryAdapter(
        lookup=lambda workspace_id, canonical_id: record,
        search=lambda *_: [],
        db=db,
    )

    identity = adapter.get_identity(workspace_id=7, canonical_evidence_id="CE-RLS-001")

    assert identity.canonical_evidence_id == "CE-RLS-001"
    assert calls == [(db, 7)]


def test_registry_search_and_parent_catalogue_reads_share_verified_workspace_scope(monkeypatch):
    calls = []
    db = object()
    parents = [{
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_connection", "pc-1"],
        "label": "Example Broker · Primary account",
        "provider_name": "Example Broker",
        "match": {"provider_connection_id": "pc-1"},
    }]

    @contextmanager
    def scope(session, *, workspace_id):
        calls.append((session, workspace_id))
        yield {"user_id": "authenticated-user", "workspace_id": str(workspace_id)}

    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    record = {**_record(), "canonical_evidence_id": "CE-RLS-001"}
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: record,
        search=lambda workspace_id, query: [record] if workspace_id == 7 else [],
        db=db,
        source_parent_catalogue=lambda workspace_id, category: parents if workspace_id == 7 and category == "BROKER_ACCOUNTS" else [],
    )

    options = adapter.list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")
    result = adapter.search_discovery_candidates(workspace_id=7, query="statement")

    assert len(options) == 1
    assert result["records"][0]["canonical_evidence_id"] == "CE-RLS-001"
    assert calls == [(db, 7), (db, 7)]



def test_production_registry_persistence_fails_closed_without_request_session():
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: _record(),
        search=lambda *_: [_record()],
    )

    import pytest

    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_REQUEST_SESSION_REQUIRED"):
        adapter._workspace_scope(7, required=True)


# Authoritative source catalogue regressions.
def test_broker_account_parents_are_loaded_from_provider_connections_and_display_ids_are_redacted(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}
    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    module = types.ModuleType("app.services.provider_connections.service")
    connection = SimpleNamespace(
        id="pc-private-connection-id",
        workspace_id=7,
        configuration={"credentials": {"account_id": "123456"}},
        provider="Example Broker",
        engine="MT5",
        environment=SimpleNamespace(value="LIVE"),
        connection_name="Primary account 123456",
    )
    module.provider_connections_service = SimpleNamespace(
        persistence=SimpleNamespace(
            workspace_connections=lambda workspace_id: [connection] if workspace_id == 7 else [],
        )
    )
    monkeypatch.setitem(sys.modules, "app.services.provider_connections.service", module)

    options = EvidenceRegistryAdapter(lookup=lambda *_: None, search=lambda *_: [], db=object()).list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")

    assert len(options) == 1
    assert options[0]["record_count"] is None
    assert options[0]["label"] == "Example Broker · Primary account [redacted] · MT5 · LIVE · ••••3456"
    assert "123456" not in str(options)
    assert "pc-private-connection-id" not in str(options)
    assert options[0]["parent_ref"].startswith("SRC-")


def test_broker_report_parents_are_loaded_from_narrow_provider_connection_catalogue(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}

    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    module = types.ModuleType("app.services.provider_connections.service")
    connection = {
        "id": "provider-private-id",
        "workspace_id": 7,
        "provider": "Example Broker",
        "configuration": {
            "provider_reporting": {
                "connections": {
                    "report-private-id": {
                        "connection_id": "report-private-id",
                        "provider_id": "Example Broker",
                        "provider_account_id": "account-private-id",
                        "status": "ACTIVE",
                        "health": "HEALTHY",
                    }
                }
            }
        },
    }
    module.provider_connections_service = SimpleNamespace(
        persistence=SimpleNamespace(
            workspace_source_catalogue=lambda workspace_id: [connection] if workspace_id == 7 else [],
            workspace_connections=lambda *_: (_ for _ in ()).throw(
                AssertionError("narrow source catalogue must be preferred")
            ),
        )
    )
    monkeypatch.setitem(sys.modules, "app.services.provider_connections.service", module)

    options = EvidenceRegistryAdapter(
        lookup=lambda *_: None, search=lambda *_: [], db=object(),
    ).list_source_parents(workspace_id=7, source_category="BROKER_REPORTS")

    assert len(options) == 1
    assert options[0]["record_count"] is None
    assert "Example Broker" in options[0]["label"]
    assert all(private not in str(options) for private in (
        "report-private-id", "provider-private-id", "account-private-id",
    ))


def test_iec_parents_are_loaded_from_workspace_topology_and_system_catalogue(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}
    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    topology_module = types.ModuleType("app.services.institutional_evidence_connectivity.persistence")
    system_module = types.ModuleType("app.services.institutional_evidence_connectivity.institutional_system_repository")

    profile = SimpleNamespace(
        institutional_profile_id="profile-private-id",
        workspace_id=7,
        legal_name="Example Institution",
    )
    node = SimpleNamespace(
        source_node_id="node-private-id",
        psc_id="psc-private-id",
        source_label="Treasury systems",
        source_category="TREASURY",
    )

    class FakeTopologyRepository:
        def list_profiles(self, workspace_id):
            return (profile,) if workspace_id == 7 else ()

        def list_nodes(self, workspace_id, profile_id):
            return (node,) if workspace_id == 7 and profile_id == "profile-private-id" else ()

    class FakeSystemRepository:
        def list(self, workspace_id, profile_id):
            if workspace_id != 7 or profile_id != "profile-private-id":
                return []
            return [{
                "system_connection_id": "system-private-id",
                "source_node_id": "node-private-id",
                "psc_id": "psc-private-id",
                "system_name": "Treasury API",
                "vendor_name": "Example Vendor",
                "state": "CAPABILITIES_DISCOVERED",
            }]

    topology_module.SQLAlchemyTopologyRepository = FakeTopologyRepository
    system_module.IECInstitutionalSystemRepository = FakeSystemRepository
    monkeypatch.setitem(sys.modules, "app.services.institutional_evidence_connectivity.persistence", topology_module)
    monkeypatch.setitem(sys.modules, "app.services.institutional_evidence_connectivity.institutional_system_repository", system_module)
    options = EvidenceRegistryAdapter(lookup=lambda *_: None, search=lambda *_: [], db=object()).list_source_parents(workspace_id=7, source_category="IEC")

    assert len(options) == 1
    assert options[0]["record_count"] is None
    assert "Example Institution" in options[0]["label"]
    assert "Treasury API" in options[0]["label"]
    assert all(private not in str(options) for private in (
        "profile-private-id", "node-private-id", "psc-private-id", "system-private-id",
    ))


# Multi-account source-parent isolation and investigation-subject relevance.
def test_broker_connection_discovered_accounts_become_separate_parent_options(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}

    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    module = types.ModuleType("app.services.provider_connections.service")
    connection = SimpleNamespace(
        id="pc-multi-private",
        workspace_id=7,
        configuration={
            "provider_source_context_id": "psc-private",
            "discovered_accounts": [
                {"account_id": "ACC-111111", "account_name": "Primary account", "currency": "USD", "platform": "MT5"},
                {"account_id": "ACC-222222", "account_name": "Secondary account", "currency": "EUR", "platform": "MT5"},
            ],
        },
        provider="Example Broker",
        engine="MT5",
        environment=SimpleNamespace(value="LIVE"),
        connection_name="Shared connection",
    )
    module.provider_connections_service = SimpleNamespace(
        persistence=SimpleNamespace(workspace_connections=lambda workspace_id: [connection] if workspace_id == 7 else []),
    )
    monkeypatch.setitem(sys.modules, "app.services.provider_connections.service", module)

    records = [
        _record(canonical_id="CE-MULTI-111", account_id="ACC-111111", metadata={"provider_connection_id": "pc-multi-private"}),
        _record(canonical_id="CE-MULTI-222", account_id="ACC-222222", metadata={"provider_connection_id": "pc-multi-private"}),
    ]
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda workspace_id, query: records if workspace_id == 7 else [],
        db=object(),
    )

    parents = adapter.list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")
    assert len(parents) == 2
    assert all(item["record_count"] is None for item in parents)
    assert "ACC-111111" not in str(parents)
    assert "ACC-222222" not in str(parents)
    assert "pc-multi-private" not in str(parents)
    assert "psc-private" not in str(parents)

    for parent in parents:
        result = adapter.search_discovery_candidates(
            workspace_id=7,
            source_category="BROKER_ACCOUNTS",
            parent_source_ref=parent["parent_ref"],
        )
        assert len(result["records"]) == 1
        assert result["records"][0]["canonical_evidence_id"] in {"CE-MULTI-111", "CE-MULTI-222"}


def test_broker_account_parent_does_not_match_another_account_on_same_connection():
    record = _record(
        canonical_id="CE-ACCOUNT-OTHER-ON-SAME-CONNECTION",
        account_id="ACCOUNT-PRIVATE-002",
        metadata={"provider_connection_id": "PC-SHARED"},
    )
    parent = {
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_account", "PC-SHARED", "ACCOUNT-PRIVATE-001"],
        "label": "Example Broker · Primary account",
        "provider_name": "Example Broker",
        "match": {
            "provider_connection_id": "PC-SHARED",
            "broker_account_id": "ACCOUNT-PRIVATE-001",
            "connection_account_count": 2,
        },
    }
    assert not EvidenceRegistryAdapter._record_matches_parent(record, parent, "BROKER_ACCOUNTS")


def test_explicit_different_investigation_subject_is_excluded():
    other_subject = _record(
        canonical_id="CE-OTHER-SUBJECT-001",
        evidence_type="BANK_STATEMENT",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
            "subject_name": "Different Client",
            "transaction_date": "2026-03-02",
            "amount": 100,
            "currency": "USD",
        },
    )
    adapter = _adapter([other_subject])

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=_requirement(),
    )

    assert result["records"] == []


def test_matching_evidence_without_subject_metadata_is_only_a_potential_match():
    unknown_subject = _record(
        canonical_id="CE-UNKNOWN-SUBJECT-001",
        evidence_type="BANK_STATEMENT",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
        },
        canonical_payload={
            "statement": {
                "transactions": [{"transaction_date": "2026-03-02", "amount": 100, "currency": "USD"}]
            }
        },
    )
    adapter = _adapter([unknown_subject])

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=_requirement(),
    )

    assert len(result["records"]) == 1
    assert result["records"][0]["relevance_state"] == "POTENTIAL_MATCH"
    assert any("subject" in reason.lower() for reason in result["records"][0]["relevance_reasons"])



def test_broker_account_name_is_not_mistaken_for_investigation_subject_name():
    account_only = _record(
        canonical_id="CE-ACCOUNT-NAME-ONLY-001",
        evidence_type="BANK_STATEMENT",
        account_name="Primary Trading Account",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
        },
        canonical_payload={
            "statement": {
                "transactions": [{"transaction_date": "2026-03-02", "amount": 100, "currency": "USD"}]
            }
        },
    )
    adapter = _adapter([account_only])
    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=_requirement(),
    )
    assert len(result["records"]) == 1
    assert result["records"][0]["relevance_state"] == "POTENTIAL_MATCH"
    assert any("subject" in reason.lower() for reason in result["records"][0]["relevance_reasons"])


def test_scope_account_name_is_compared_only_with_account_name_metadata():
    record = _record(
        canonical_id="CE-SCOPED-ACCOUNT-NAME-001",
        evidence_type="BANK_STATEMENT",
        account_name="Primary Trading Account",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement",
            "account_name": "Primary Trading Account",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
            "jurisdiction": "Tanzania",
        },
        canonical_payload={
            "statement": {
                "transactions": [{"transaction_date": "2026-03-02", "amount": 100, "currency": "USD"}]
            }
        },
    )
    requirement = _requirement()
    requirement["scope_json"]["included_subjects"] = [{"account_name": "Primary Trading Account"}]
    result = _adapter([record]).search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=requirement,
    )
    assert len(result["records"]) == 1
    assert result["records"][0]["relevance_state"] == "STRONG_MATCH"


def test_discovered_account_duplicates_are_case_insensitive_and_counted_once(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}
    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    module = types.ModuleType("app.services.provider_connections.service")
    connection = SimpleNamespace(
        id="pc-connection-multi",
        workspace_id=7,
        configuration={"discovered_accounts": [
            {"account_id": "Account-ABC123", "account_name": "Primary"},
            {"account_id": "account-abc123", "account_name": "Primary duplicate"},
            {"account_id": "Account-XYZ789", "account_name": "Secondary"},
        ]},
        provider="Example Broker",
        engine="MT5",
        environment=SimpleNamespace(value="LIVE"),
        connection_name="Shared connection",
    )
    module.provider_connections_service = SimpleNamespace(
        persistence=SimpleNamespace(workspace_connections=lambda workspace_id: [connection] if workspace_id == 7 else [])
    )
    monkeypatch.setitem(sys.modules, "app.services.provider_connections.service", module)
    options = EvidenceRegistryAdapter(lookup=lambda *_: None, search=lambda *_: [], db=object()).list_source_parents(
        workspace_id=7, source_category="BROKER_ACCOUNTS"
    )
    assert len(options) == 2
    assert len({option["parent_ref"] for option in options}) == 2
    assert all(option["record_count"] is None for option in options)
    assert all("pc-connection-multi" not in str(option) for option in options)
    assert all("Account-ABC123" not in str(option) and "Account-XYZ789" not in str(option) for option in options)
    assert any("••••C123" in option["label"] for option in options)
    assert any("••••Z789" in option["label"] for option in options)



def test_generic_nested_name_does_not_establish_investigation_subject_match():
    unrelated_name = _record(
        canonical_id="CE-GENERIC-NAME-001",
        evidence_type="BANK_STATEMENT",
        metadata={
            "evidence_family": "ACCOUNT_ACTIVITY",
            "evidence_summary": "Account statement",
            "period_start": "2026-03-01",
            "period_end": "2026-03-31",
            "jurisdiction": "Tanzania",
            "instrument": {"name": "Example Client"},
        },
        canonical_payload={
            "statement": {
                "transactions": [{"transaction_date": "2026-03-02", "amount": 100, "currency": "USD"}]
            }
        },
    )
    result = _adapter([unrelated_name]).search_discovery_candidates(
        workspace_id=7,
        source_category="ALL",
        requirement=_requirement(),
    )
    assert len(result["records"]) == 1
    assert result["records"][0]["relevance_state"] == "POTENTIAL_MATCH"
    assert any("subject" in reason.lower() for reason in result["records"][0]["relevance_reasons"])


@pytest.mark.parametrize("category", ["BROKER_ACCOUNTS", "BROKER_REPORTS", "IEC"])
def test_empty_authoritative_parent_catalogue_skips_workspace_wide_registry_scan(category):
    def unexpected_registry_scan(*_args, **_kwargs):
        raise AssertionError("empty source catalogue must not trigger a workspace-wide Registry scan")

    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=unexpected_registry_scan,
        source_parent_catalogue=lambda workspace_id, source_category: [],
    )

    assert adapter.list_source_parents(workspace_id=7, source_category=category) == []


def _cursor_test_records(count=30):
    from datetime import datetime, timedelta, timezone

    anchor = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
    rows = []
    for index in range(count):
        record = _record(
            canonical_id=f"CE-CURSOR-{index:04d}",
            evidence_type="BANK_STATEMENT",
            metadata={"evidence_summary": "Account activity statement"},
        )
        record["registered_at"] = (anchor - timedelta(minutes=index)).isoformat()
        rows.append(record)
    return rows


def _cursor_page_reader(records):
    from datetime import datetime

    def read_page(**kwargs):
        direction = kwargs["direction"]
        rows = sorted(
            (row for row in records if row["workspace_id"] == kwargs["workspace_id"]),
            key=lambda row: (datetime.fromisoformat(row["registered_at"]), row["canonical_evidence_id"]),
            reverse=(direction == "next"),
        )
        cursor_at = kwargs.get("cursor_registered_at")
        cursor_id = kwargs.get("cursor_evidence_id")
        if cursor_at is not None and cursor_id:
            anchor = (cursor_at, cursor_id)
            if direction == "next":
                rows = [row for row in rows if (datetime.fromisoformat(row["registered_at"]), row["canonical_evidence_id"]) < anchor]
            else:
                rows = [row for row in rows if (datetime.fromisoformat(row["registered_at"]), row["canonical_evidence_id"]) > anchor]
        return rows[: kwargs["limit"]]

    return read_page


def test_cursor_pagination_returns_adjacent_next_and_previous_pages_without_full_search():
    records = _cursor_test_records(75)
    read_page = _cursor_page_reader(records)
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("cursor discovery must not hydrate workspace search")),
        discovery_page=read_page,
        source_parent_catalogue=lambda *_: [],
    )

    first = adapter.search_discovery_candidates(workspace_id=7, source_category="ALL", limit=25)
    assert len(first["records"]) == 25
    assert first["pagination"]["has_previous"] is False
    assert first["pagination"]["has_next"] is True
    assert first["pagination"]["next_cursor"]
    assert first["pagination"]["total_records"] is None

    second = adapter.search_discovery_candidates(
        workspace_id=7, source_category="ALL", limit=25,
        cursor=first["pagination"]["next_cursor"], direction="next",
    )
    assert [item["canonical_evidence_id"] for item in second["records"]] == [
        f"CE-CURSOR-{index:04d}" for index in range(25, 50)
    ]
    assert second["pagination"]["has_previous"] is True
    assert second["pagination"]["has_next"] is True

    third = adapter.search_discovery_candidates(
        workspace_id=7, source_category="ALL", limit=25,
        cursor=second["pagination"]["next_cursor"], direction="next",
    )
    assert [item["canonical_evidence_id"] for item in third["records"]] == [
        f"CE-CURSOR-{index:04d}" for index in range(50, 75)
    ]
    assert third["pagination"]["has_previous"] is True
    assert third["pagination"]["has_next"] is False

    returned_second = adapter.search_discovery_candidates(
        workspace_id=7, source_category="ALL", limit=25,
        cursor=third["pagination"]["previous_cursor"], direction="previous",
    )
    assert [item["canonical_evidence_id"] for item in returned_second["records"]] == [
        item["canonical_evidence_id"] for item in second["records"]
    ]
    assert returned_second["pagination"]["has_previous"] is True
    assert returned_second["pagination"]["has_next"] is True

    returned_first = adapter.search_discovery_candidates(
        workspace_id=7, source_category="ALL", limit=25,
        cursor=returned_second["pagination"]["previous_cursor"], direction="previous",
    )
    assert [item["canonical_evidence_id"] for item in returned_first["records"]] == [
        item["canonical_evidence_id"] for item in first["records"]
    ]
    assert returned_first["pagination"]["has_previous"] is False
    assert returned_first["pagination"]["has_next"] is True


def test_discovery_uses_bounded_adaptive_database_batches_and_emits_stage_diagnostics(caplog):
    import logging

    records = _cursor_test_records(75)
    page_calls = []

    def read_page(**kwargs):
        page_calls.append(kwargs)
        return _cursor_page_reader(records)(**kwargs)

    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("cursor discovery must not hydrate workspace search")),
        discovery_page=read_page,
        source_parent_catalogue=lambda *_: [],
    )

    with caplog.at_level(logging.INFO, logger=registry_module.logger.name):
        result = adapter.search_discovery_candidates(workspace_id=7, source_category="ALL", limit=25)

    assert len(result["records"]) == 25
    assert page_calls
    assert page_calls[0]["limit"] == 100
    assert "TTL_PERF event=iis_registry_discovery_page" in caplog.text
    assert "db_pages=1" in caplog.text
    assert "scanned_rows=26" in caplog.text
    assert "returned=25" in caplog.text


def test_discovery_adaptively_increases_database_batch_after_low_candidate_yield():
    records = _cursor_test_records(400)
    # The first 100 newest candidates are archived and therefore rejected by
    # the canonical eligibility rule. Later rows are eligible. The reader is
    # expected to request a larger second batch rather than repeating many
    # small database round-trips.
    for record in records[:100]:
        record["lifecycle"] = "ARCHIVED"

    page_calls = []

    def read_page(**kwargs):
        page_calls.append(kwargs)
        return _cursor_page_reader(records)(**kwargs)

    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("cursor discovery must not hydrate workspace search")),
        discovery_page=read_page,
        source_parent_catalogue=lambda *_: [],
    )

    result = adapter.search_discovery_candidates(workspace_id=7, source_category="ALL", limit=25)

    assert len(result["records"]) == 25
    assert [call["limit"] for call in page_calls[:2]] == [100, 200]
    assert result["pagination"]["scanned_rows"] == 126


def test_record_sections_reuse_immutable_registry_mappings_without_copying():
    provider = {"provider_name": "Example Broker"}
    metadata = {"provider_connection_id": "PC-1"}
    canonical = {"summary": "Account statement"}
    provenance = {"source_system": "cTrader"}
    record = {
        "provider": provider,
        "metadata": metadata,
        "canonical_payload": canonical,
        "provenance_payload": provenance,
    }

    sections = EvidenceRegistryAdapter._record_sections(record)

    assert sections == (provider, metadata, canonical, provenance)
    assert sections[0] is provider
    assert sections[1] is metadata
    assert sections[2] is canonical
    assert sections[3] is provenance


def test_selected_parent_matching_skips_redundant_category_descriptor_traversal(monkeypatch):
    record = _record(
        canonical_id="CE-PARENT-SKIP-CATEGORY-001",
        metadata={"provider_connection_id": "PC-PRIMARY"},
    )
    parent = {
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_connection", "PC-PRIMARY"],
        "label": "Example Broker · Primary connection",
        "match": {"provider_connection_id": "PC-PRIMARY"},
    }

    def forbidden_category_inference(cls, candidate):
        raise AssertionError("selected-parent discovery already knows the source category")

    monkeypatch.setattr(EvidenceRegistryAdapter, "_source_category", classmethod(forbidden_category_inference))
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("cursor path must not hydrate workspace search")),
        discovery_page=lambda **kwargs: [record],
        source_parent_catalogue=lambda *_: [parent],
    )
    parent_ref = adapter.list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")[0]["parent_ref"]

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="BROKER_ACCOUNTS",
        parent_source_ref=parent_ref,
        requirement=None,
        limit=25,
    )

    assert [item["canonical_evidence_id"] for item in result["records"]] == [record["canonical_evidence_id"]]



def test_selected_parent_cursor_page_passes_narrow_authoritative_identity_values():
    record = _record(
        canonical_id="CE-PARENT-CURSOR-001",
        metadata={
            "provider_connection_id": "PC-PRIMARY",
            "provider_source_context_id": "PSC-PRIMARY",
        },
    )
    parent = {
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_account", "PC-PRIMARY", "ACCOUNT-PRIVATE-001"],
        "label": "Example Broker · Primary Trading Account",
        "provider_name": "Example Broker",
        "match": {
            "provider_connection_id": "PC-PRIMARY",
            "provider_source_context_id": "PSC-PRIMARY",
            "broker_account_id": "ACCOUNT-PRIVATE-001",
            "broker_server": "Demo Server",
        },
    }
    page_calls = []

    def read_page(**kwargs):
        page_calls.append(kwargs)
        return [record] if kwargs["workspace_id"] == 7 else []

    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: (_ for _ in ()).throw(AssertionError("cursor path must not hydrate workspace search")),
        discovery_page=read_page,
        source_parent_catalogue=lambda *_: [parent],
    )
    option = adapter.list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")[0]

    result = adapter.search_discovery_candidates(
        workspace_id=7,
        source_category="BROKER_ACCOUNTS",
        parent_source_ref=option["parent_ref"],
        limit=25,
    )

    assert [item["canonical_evidence_id"] for item in result["records"]] == [record["canonical_evidence_id"]]
    assert page_calls
    assert set(page_calls[0]["parent_match_values"]) == {
        "PC-PRIMARY", "PSC-PRIMARY", "ACCOUNT-PRIVATE-001", "Demo Server",
    }


def test_cursor_is_bound_to_workspace_and_search_filters():
    records = _cursor_test_records(30)
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: [],
        discovery_page=_cursor_page_reader(records),
        source_parent_catalogue=lambda *_: [],
    )
    first = adapter.search_discovery_candidates(workspace_id=7, source_category="ALL", query="statement")
    cursor = first["pagination"]["next_cursor"]
    assert cursor

    with pytest.raises(ValueError, match="workspace or filters"):
        adapter.search_discovery_candidates(
            workspace_id=8, source_category="ALL", query="statement", cursor=cursor,
        )
    with pytest.raises(ValueError, match="workspace or filters"):
        adapter.search_discovery_candidates(
            workspace_id=7, source_category="ALL", query="different", cursor=cursor,
        )


def test_legacy_offset_compatibility_uses_cursor_backend_and_returns_previous_cursor():
    records = _cursor_test_records(30)
    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=lambda *_: [],
        discovery_page=_cursor_page_reader(records),
        source_parent_catalogue=lambda *_: [],
    )
    second = adapter.search_discovery_candidates(
        workspace_id=7, source_category="ALL", limit=25, offset=25,
    )
    assert len(second["records"]) == 5
    assert second["pagination"]["has_previous"] is True
    assert second["pagination"]["has_next"] is False
    assert second["pagination"]["previous_cursor"]


def test_production_catalogue_reader_prefers_narrow_provider_connection_projection(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}

    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    module = types.ModuleType("app.services.provider_connections.service")
    connection = {
        "id": "pc-projection",
        "workspace_id": 7,
        "configuration": {"discovered_accounts": [{"account_id": "ACC-123456"}]},
        "provider": "Example Broker",
        "engine": "MT5",
        "environment": "LIVE",
        "connection_name": "Primary account",
    }
    module.provider_connections_service = SimpleNamespace(
        persistence=SimpleNamespace(
            workspace_source_catalogue=lambda workspace_id: [connection],
            workspace_connections=lambda *_: (_ for _ in ()).throw(AssertionError("full domain rows should not be loaded")),
        )
    )
    monkeypatch.setitem(sys.modules, "app.services.provider_connections.service", module)

    parents = EvidenceRegistryAdapter(lookup=lambda *_: None, search=lambda *_: [], db=object()).list_source_parents(
        workspace_id=7, source_category="BROKER_ACCOUNTS"
    )
    assert len(parents) == 1
    assert "••••3456" in parents[0]["label"]
    assert "ACC-123456" not in str(parents)
    assert "pc-projection" not in str(parents)


def test_iec_source_catalogue_uses_workspace_batch_readers_when_available(monkeypatch):
    @contextmanager
    def scope(session, *, workspace_id):
        yield {"user_id": "verified-user", "workspace_id": str(workspace_id)}

    monkeypatch.setattr(registry_module, "verified_workspace_rls_scope", scope)
    topology_module = types.ModuleType("app.services.institutional_evidence_connectivity.persistence")
    system_module = types.ModuleType("app.services.institutional_evidence_connectivity.institutional_system_repository")
    profile = SimpleNamespace(institutional_profile_id="profile-batch", workspace_id=7, legal_name="Example Institution")
    node = SimpleNamespace(
        source_node_id="node-batch", institutional_profile_id="profile-batch", psc_id="psc-batch",
        source_label="Treasury node", source_category="TREASURY",
    )
    class FakeTopologyRepository:
        def list_profiles(self, workspace_id):
            return (profile,) if workspace_id == 7 else ()
        def list_nodes_for_workspace(self, workspace_id):
            return (node,) if workspace_id == 7 else ()
        def list_nodes(self, *_):
            raise AssertionError("per-profile node queries must not run when batch reader exists")

    class FakeSystemRepository:
        def list_for_workspace(self, workspace_id):
            return [{
                "workspace_id": 7,
                "institutional_profile_id": "profile-batch",
                "system_connection_id": "system-batch",
                "source_node_id": "node-batch",
                "psc_id": "psc-batch",
                "system_name": "Treasury API",
                "vendor_name": "Example Vendor",
                "state": "CAPABILITIES_DISCOVERED",
            }] if workspace_id == 7 else []
        def list(self, *_):
            raise AssertionError("per-profile system queries must not run when batch reader exists")

    topology_module.SQLAlchemyTopologyRepository = FakeTopologyRepository
    system_module.IECInstitutionalSystemRepository = FakeSystemRepository
    monkeypatch.setitem(sys.modules, "app.services.institutional_evidence_connectivity.persistence", topology_module)
    monkeypatch.setitem(sys.modules, "app.services.institutional_evidence_connectivity.institutional_system_repository", system_module)

    parents = EvidenceRegistryAdapter(lookup=lambda *_: None, search=lambda *_: [], db=object()).list_source_parents(
        workspace_id=7, source_category="IEC"
    )
    assert len(parents) == 1
    assert "Treasury API" in parents[0]["label"]
    assert "system-batch" not in str(parents)


# Real TTL ContextVar / SQLAlchemy after_begin integration, not a mocked scope.
def test_verified_rls_context_is_inherited_by_independent_repository_sessions_only_for_scope_lifetime():
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import Session, sessionmaker
    from app.core.rls_context import (
        apply_rls_context_after_begin,
        context_values,
        set_rls_context,
        verified_workspace_rls_scope,
    )

    class IsolatedRlsSession(Session):
        pass

    engine = create_engine("sqlite://")
    event.listen(IsolatedRlsSession, "after_begin", apply_rls_context_after_begin)
    factory = sessionmaker(bind=engine, class_=IsolatedRlsSession, expire_on_commit=False)
    request_session = factory()
    set_rls_context(
        request_session,
        user_id=41,
        workspace_id=7,
        session_token_hash="a" * 64,
        platform_user_directory=True,
    )

    try:
        with verified_workspace_rls_scope(request_session, workspace_id=7):
            repository_session = factory()
            try:
                repository_session.execute(text("SELECT 1"))
                inherited = context_values(repository_session)
                assert inherited["user_id"] == "41"
                assert inherited["workspace_id"] == "7"
                assert inherited["session_token_hash"] == ""
                assert inherited["platform_user_directory"] == ""
            finally:
                repository_session.close()

        # A later independent Session must not retain the prior request's scope.
        outside_scope_session = factory()
        try:
            outside_scope_session.execute(text("SELECT 1"))
            assert not any(context_values(outside_scope_session).values())
        finally:
            outside_scope_session.close()
    finally:
        request_session.close()
        engine.dispose()


def test_verified_rls_scope_rejects_missing_or_mismatched_request_context():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from app.core.rls_context import set_rls_context, verified_workspace_rls_scope

    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, class_=Session)
    request_session = factory()
    try:
        with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED"):
            with verified_workspace_rls_scope(request_session, workspace_id=7):
                pass

        set_rls_context(request_session, user_id=41, workspace_id=8)
        with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH"):
            with verified_workspace_rls_scope(request_session, workspace_id=7):
                pass
    finally:
        request_session.close()
        engine.dispose()


def test_rls_after_begin_preserves_explicit_child_session_context_without_merging_request_scope():
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import Session, sessionmaker
    from app.core.rls_context import (
        apply_rls_context_after_begin,
        set_rls_context,
        verified_workspace_rls_scope,
    )

    class IsolatedRlsSession(Session):
        pass

    engine = create_engine("sqlite://")
    event.listen(IsolatedRlsSession, "after_begin", apply_rls_context_after_begin)
    factory = sessionmaker(bind=engine, class_=IsolatedRlsSession)
    request_session = factory()
    conflicting_session = factory()
    set_rls_context(request_session, user_id=41, workspace_id=7)
    set_rls_context(conflicting_session, user_id=99, workspace_id=8)

    try:
        with verified_workspace_rls_scope(request_session, workspace_id=7):
            conflicting_session.execute(text("SELECT 1"))
            # Explicitly scoped repository sessions keep their own context;
            # the request scope is inherited only by otherwise unscoped sessions.
            assert conflicting_session.info["ttl_rls_context"]["user_id"] == "99"
            assert conflicting_session.info["ttl_rls_context"]["workspace_id"] == "8"
    finally:
        request_session.close()
        conflicting_session.close()
        engine.dispose()


def test_broker_account_match_rejects_same_account_identifier_from_another_connection():
    record = _record(
        canonical_id="CE-SAME-ACCOUNT-DIFFERENT-CONNECTION",
        account_id="DUPLICATE-ACCOUNT-001",
        metadata={"provider_connection_id": "PC-OTHER"},
    )
    parent = {
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_account", "PC-AUTHORIZED", "DUPLICATE-ACCOUNT-001"],
        "label": "Example Broker · Primary account",
        "provider_name": "Example Broker",
        "match": {
            "provider_connection_id": "PC-AUTHORIZED",
            "broker_account_id": "DUPLICATE-ACCOUNT-001",
            "connection_account_count": 1,
        },
    }
    assert not EvidenceRegistryAdapter._record_matches_parent(record, parent, "BROKER_ACCOUNTS")


def test_broker_report_match_rejects_conflicting_provider_connection_or_account():
    parent = {
        "source_category": "BROKER_REPORTS",
        "parent_key": ["provider_reporting_connection", "REPORT-A"],
        "label": "Example Broker · Reporting connection",
        "match": {
            "reporting_connection_id": "REPORT-A",
            "provider_connection_id": "PC-AUTHORIZED",
            "provider_account_id": "ACCOUNT-A",
        },
    }
    wrong_connection = _record(
        canonical_id="CE-REPORT-WRONG-CONNECTION",
        evidence_type="BROKER_REPORT",
        metadata={
            "reporting_connection_id": "REPORT-A",
            "provider_connection_id": "PC-OTHER",
            "report_id": "MONTHLY",
        },
    )
    wrong_account = _record(
        canonical_id="CE-REPORT-WRONG-ACCOUNT",
        evidence_type="BROKER_REPORT",
        account_id="ACCOUNT-B",
        metadata={
            "reporting_connection_id": "REPORT-A",
            "provider_connection_id": "PC-AUTHORIZED",
            "report_id": "MONTHLY",
        },
    )
    assert not EvidenceRegistryAdapter._record_matches_parent(wrong_connection, parent, "BROKER_REPORTS")
    assert not EvidenceRegistryAdapter._record_matches_parent(wrong_account, parent, "BROKER_REPORTS")


def test_iec_match_rejects_conflicting_node_even_when_system_connection_matches():
    record = _record(
        canonical_id="CE-IEC-CONFLICTING-NODE",
        evidence_type="INSTITUTIONAL_STATEMENT",
        metadata={
            "institutional_profile_id": "PROFILE-A",
            "source_node_id": "NODE-OTHER",
            "institutional_source_connection_id": "SYSTEM-A",
        },
    )
    parent = {
        "source_category": "IEC",
        "parent_key": ["iec_system_connection", "PROFILE-A", "NODE-A", "SYSTEM-A"],
        "label": "Example Institution · Treasury Node · Custody API",
        "match": {
            "institutional_profile_id": "PROFILE-A",
            "source_node_id": "NODE-A",
            "system_connection_id": "SYSTEM-A",
        },
    }
    assert not EvidenceRegistryAdapter._record_matches_parent(record, parent, "IEC")



def test_duplicate_broker_account_identifier_requires_connection_or_source_context_provenance():
    ambiguous_parent = {
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_account", "PC-A", "DUPLICATE-LOGIN"],
        "label": "Example Broker · Trading account",
        "match": {
            "provider_connection_id": "PC-A",
            "provider_source_context_id": "PSC-A",
            "broker_account_id": "DUPLICATE-LOGIN",
            "workspace_account_identity_count": 2,
        },
    }
    unscoped_record = _record(
        canonical_id="CE-AMBIGUOUS-ACCOUNT-LOGIN",
        account_id="DUPLICATE-LOGIN",
        metadata={},
    )
    scoped_record = _record(
        canonical_id="CE-SCOPED-ACCOUNT-LOGIN",
        account_id="DUPLICATE-LOGIN",
        metadata={"provider_connection_id": "pc-a"},
    )
    assert not EvidenceRegistryAdapter._record_matches_parent(
        unscoped_record, ambiguous_parent, "BROKER_ACCOUNTS"
    )
    assert EvidenceRegistryAdapter._record_matches_parent(
        scoped_record, ambiguous_parent, "BROKER_ACCOUNTS"
    )


def test_broker_report_account_match_cannot_replace_reporting_connection_identity():
    parent = {
        "source_category": "BROKER_REPORTS",
        "parent_key": ["provider_reporting_connection", "REPORT-A"],
        "label": "Example Broker · Reporting connection",
        "match": {
            "reporting_connection_id": "REPORT-A",
            "provider_connection_id": "PC-A",
            "provider_account_id": "ACCOUNT-A",
            "provider_connection_reporting_parent_count": 1,
        },
    }
    account_only_record = _record(
        canonical_id="CE-REPORT-ACCOUNT-ONLY",
        evidence_type="BROKER_REPORT",
        account_id="ACCOUNT-A",
        metadata={"report_id": "MONTHLY"},
    )
    exact_provider_connection_record = _record(
        canonical_id="CE-REPORT-EXACT-PROVIDER-CONNECTION",
        evidence_type="BROKER_REPORT",
        account_id="ACCOUNT-A",
        metadata={"provider_connection_id": "pc-a", "report_id": "MONTHLY"},
    )
    ambiguous_parent = {
        **parent,
        "match": {**parent["match"], "provider_connection_reporting_parent_count": 2},
    }
    assert not EvidenceRegistryAdapter._record_matches_parent(
        account_only_record, parent, "BROKER_REPORTS"
    )
    assert EvidenceRegistryAdapter._record_matches_parent(
        exact_provider_connection_record, parent, "BROKER_REPORTS"
    )
    assert not EvidenceRegistryAdapter._record_matches_parent(
        exact_provider_connection_record, ambiguous_parent, "BROKER_REPORTS"
    )


def test_parent_catalogue_does_not_scan_registry_to_decorate_source_options():
    parent = {
        "source_category": "BROKER_ACCOUNTS",
        "parent_key": ["provider_account", "connection-1", "account-1"],
        "label": "Example broker · Trading account",
        "provider_name": "Example broker",
        "match": {
            "provider_connection_id": "connection-1",
            "broker_account_id": "account-1",
        },
    }

    def forbidden_registry_scan(*_args, **_kwargs):
        raise AssertionError("parent catalogue must not read Registry records")

    adapter = EvidenceRegistryAdapter(
        lookup=lambda *_: None,
        search=forbidden_registry_scan,
        source_parent_catalogue=lambda workspace_id, category: [parent]
        if workspace_id == 7 and category == "BROKER_ACCOUNTS" else [],
    )

    options = adapter.list_source_parents(workspace_id=7, source_category="BROKER_ACCOUNTS")

    assert len(options) == 1
    assert options[0]["record_count"] is None
    assert options[0]["latest_registered_at"] is None
    assert options[0]["label"] == "Example broker · Trading account"
    assert "connection-1" not in str(options)
    assert "account-1" not in str(options)


def test_normalized_search_expression_matches_immutable_index_contract():
    from sqlalchemy import column, select
    from sqlalchemy.dialects import postgresql

    from app.services.evidence_registry_v2.persistence.search_expressions import (
        registry_discovery_normalized_search_predicate,
        registry_discovery_searchable_text_expression,
    )

    names = [
        "canonical_evidence_id",
        "evidence_type",
        "evidence_hash",
        "provider_id",
        "provider_name",
        "provider_platform",
        "broker_server",
        "broker_account_id",
        "broker_account_name",
        "metadata",
        "provenance_payload",
    ]
    columns = [column(name) for name in names]

    expression = registry_discovery_searchable_text_expression(columns)
    predicate = registry_discovery_normalized_search_predicate(columns, "ctrader")
    compiled = str(select(predicate).compile(dialect=postgresql.dialect())).lower()

    assert expression is not None
    assert predicate is not None
    assert "concat_ws" not in compiled
    assert compiled.count("coalesce(cast(") == len(names)
    assert compiled.count(" || ") == (len(names) - 1) * 2
    assert "regexp_replace" in compiled
    assert "[^a-z0-9]" in compiled
    assert "canonical_payload" not in compiled
    positions = [compiled.index(f"cast({name} as text)") for name in names]
    assert positions == sorted(positions)


def test_normalized_search_expression_skips_empty_and_non_ascii_tokens():
    from sqlalchemy import column

    from app.services.evidence_registry_v2.persistence.search_expressions import (
        registry_discovery_normalized_search_predicate,
    )

    columns = [column("canonical_evidence_id")]
    assert registry_discovery_normalized_search_predicate(columns, "") is None
    assert registry_discovery_normalized_search_predicate(columns, "café") is None
