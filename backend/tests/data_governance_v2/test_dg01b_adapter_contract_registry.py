from __future__ import annotations

from app.services.data_governance_v2.adapter_registry import (
    CONTRACT_VERSION,
    REGISTRY_VERSION,
    get_adapter_contract_for_test,
    get_adapter_contract_metadata,
    registered_workspace_record_types,
)


EXPECTED_WORKSPACE_RECORD_TYPES = {
    "WORKSPACE_IDENTITY",
    "WORKSPACE_MEMBERSHIP",
    "INSTITUTIONAL_PROFILE",
    "WORKSPACE_PREFERENCES",
    "PROVIDER_CONNECTION",
    "BROKER_CONNECTION",
    "TRADING_RECORD",
    "REGISTERED_EVIDENCE",
    "CLAIM_RECORD",
    "CLAIM_SNAPSHOT",
    "INVESTIGATION_CASE",
    "INVESTIGATION_PRESERVATION",
    "WORKSPACE_AUDIT_EVENT",
    "NOTIFICATION_EVENT",
    "MARKET_ENVIRONMENT_RECORD",
    "PROVIDER_REPORT",
    "PUBLIC_TRUST_RECORD",
}


EXPECTED_BINDINGS = {
    "WORKSPACE_IDENTITY": ("workspace_settings_v2", "workspace_identity", "1.0"),
    "WORKSPACE_MEMBERSHIP": ("administration_v2", "workspace_membership", "1.0"),
    "INSTITUTIONAL_PROFILE": ("workspace_settings_v2", "institutional_profile", "1.0"),
    "WORKSPACE_PREFERENCES": ("workspace_settings_v2", "workspace_preferences", "1.0"),
    "PROVIDER_CONNECTION": ("provider_connections_v2", "provider_connection", "1.0"),
    "BROKER_CONNECTION": ("provider_connections_v2", "broker_connection", "1.0"),
    "TRADING_RECORD": ("desktop_trading_engine", "trading_record", "1.0"),
    "REGISTERED_EVIDENCE": ("evidence_registry_v2", "registered_evidence", "1.0"),
    "CLAIM_RECORD": ("claim_operations_v2", "claim_record", "1.0"),
    "CLAIM_SNAPSHOT": ("claim_operations_v2", "claim_snapshot", "1.0"),
    "INVESTIGATION_CASE": ("investigation_center_v2", "investigation_case", "1.0"),
    "INVESTIGATION_PRESERVATION": ("investigation_center_v2", "preservation_record", "1.0"),
    "WORKSPACE_AUDIT_EVENT": ("audit_service", "workspace_audit_event", "1.0"),
    "NOTIFICATION_EVENT": ("notifications_v2", "notification_event", "1.0"),
    "MARKET_ENVIRONMENT_RECORD": ("market_environment_v2", "market_environment_record", "1.0"),
    "PROVIDER_REPORT": ("provider_reporting_engine", "provider_report", "1.0"),
    "PUBLIC_TRUST_RECORD": ("public_trust_layer_v2", "public_trust_record", "1.0"),
}

FORBIDDEN_PROJECTION_FIELDS = {
    "configuration",
    "statistics",
    "description",
    "case_purpose",
    "relevance_basis",
    "dimension_codes",
    "actor_id",
    "source_system",
    "source_name",
    "adapter_name",
    "adapter_provider",
    "trade_fingerprint",
    "filename",
    "account_id",
    "canonical_payload",
    "provenance_payload",
    "metadata_json",
    "payload_json",
    "safe_context_json",
    "bundle_json",
    "snapshot_payload",
    "context_payload",
    "request_payload",
    "input_snapshot",
    "storage_key",
    "token",
    "token_hash",
    "email",
    "billing_email",
    "plan_code",
    "billing_status",
    "account_balance",
    "account_equity",
    "old_state",
    "new_state",
    "handling_instruction",
    "restricted_access_requirements_json",
    "source_lineage_json",
}


def _resolve(code: str):
    contract = get_adapter_contract_for_test(code)
    assert contract is not None
    return get_adapter_contract_metadata(
        record_type_code=code,
        source_adapter_key=contract.source_adapter_key,
        source_entity_kind=contract.source_entity_kind,
        scope_kind="WORKSPACE",
        adapter_contract_version=contract.contract_version,
    )


def test_registry_covers_exactly_all_seventeen_workspace_catalogue_families():
    assert set(registered_workspace_record_types()) == EXPECTED_WORKSPACE_RECORD_TYPES
    assert REGISTRY_VERSION == "1.0"
    assert CONTRACT_VERSION == "1.0"


def test_registry_bindings_match_the_seeded_catalogue_contracts():
    assert set(EXPECTED_BINDINGS) == EXPECTED_WORKSPACE_RECORD_TYPES
    for code, expected in EXPECTED_BINDINGS.items():
        contract = get_adapter_contract_for_test(code)
        assert contract is not None
        assert (
            contract.source_adapter_key,
            contract.source_entity_kind,
            contract.contract_version,
        ) == expected


def test_all_registered_contract_bindings_match_and_remain_metadata_only():
    for code in EXPECTED_WORKSPACE_RECORD_TYPES:
        mapping = _resolve(code)
        assert mapping["binding_status"] == "MATCH", code
        assert mapping["activation_enabled"] is False, code
        assert mapping["mapping_status"] in {
            "MAPPED_METADATA_ONLY",
            "PARTIAL_METADATA_ONLY",
            "DEFERRED",
        }
        if mapping["mapping_status"] == "DEFERRED":
            assert mapping["source_relations"] == [], code
        else:
            assert mapping["source_relations"], code


def test_catalogue_binding_mismatch_fails_closed_without_relations():
    contract = get_adapter_contract_for_test("REGISTERED_EVIDENCE")
    assert contract is not None
    result = get_adapter_contract_metadata(
        record_type_code="REGISTERED_EVIDENCE",
        source_adapter_key="client_supplied_table_name",
        source_entity_kind=contract.source_entity_kind,
        scope_kind="WORKSPACE",
        adapter_contract_version=contract.contract_version,
    )
    assert result["mapping_status"] == "DEFERRED"
    assert result["binding_status"] == "MISMATCH"
    assert result["activation_enabled"] is False
    assert result["source_relations"] == []


def test_non_workspace_catalogue_entries_do_not_expose_workspace_source_relations():
    result = get_adapter_contract_metadata(
        record_type_code="ACCOUNT_SECURITY_EVENT",
        source_adapter_key="audit_service",
        source_entity_kind="account_security_event",
        scope_kind="ACCOUNT_SECURITY",
        adapter_contract_version="1.0",
    )
    assert result["mapping_status"] == "NOT_WORKSPACE_SCOPED"
    assert result["activation_enabled"] is False
    assert result["source_relations"] == []


def test_unknown_workspace_record_type_fails_closed():
    result = get_adapter_contract_metadata(
        record_type_code="UNREGISTERED_RECORD",
        source_adapter_key="anything",
        source_entity_kind="anything",
        scope_kind="WORKSPACE",
        adapter_contract_version="1.0",
    )
    assert result["mapping_status"] == "DEFERRED"
    assert result["binding_status"] == "UNREGISTERED"
    assert result["source_relations"] == []


def test_market_environment_mapping_excludes_shared_open_policy_relations():
    mapping = _resolve("MARKET_ENVIRONMENT_RECORD")
    names = {x["relation_name"] for x in mapping["source_relations"]}
    excluded = {x["relation_name"] for x in mapping["excluded_relations"]}
    assert mapping["mapping_status"] == "MAPPED_METADATA_ONLY"
    assert mapping["activation_enabled"] is False
    assert names == {
        "market_environment_analytics_batches",
        "market_environment_analytics_results",
        "market_environment_claim_context_snapshots",
        "market_environment_acquisition_runs",
        "market_environment_audit_events",
    }
    assert excluded == {
        "market_environment_connectors",
        "market_environment_datasets",
        "market_environment_observations",
        "market_environment_releases",
        "market_environment_series",
        "market_environment_sources",
        "market_environment_states",
        "market_environment_dimensions",
        "market_environment_indicators",
        "market_environment_state_scope_profiles",
    }


def test_provider_reporting_maps_only_request_bound_aiv2_artifacts():
    mapping = _resolve("PROVIDER_REPORT")
    assert mapping["mapping_status"] == "PARTIAL_METADATA_ONLY"
    assert mapping["binding_status"] == "MATCH"
    assert mapping["activation_enabled"] is False

    relations = _mapping_relations(mapping)
    assert set(relations) == {
        "ttl_artifact_integrity_records_v2",
        "ttl_artifact_integrity_components_v2",
        "ttl_artifact_integrity_events_v2",
    }
    root = relations["ttl_artifact_integrity_records_v2"]
    assert root["role"] == "ROOT"
    assert root["record_key"] == ["workspace_id", "artifact_id", "artifact_version"]
    assert "producer_domain = PROVIDER_REPORTING" in root["scope_rule"]
    assert "producer_kind = RAW_PROVIDER_REPORT" in root["scope_rule"]
    assert "artifact_role = SOURCE_REPORT" in root["scope_rule"]
    assert {"provider_id", "report_id", "manifest_sha256", "content_sha256"} <= set(root["projection_fields"])

    components = relations["ttl_artifact_integrity_components_v2"]
    events = relations["ttl_artifact_integrity_events_v2"]
    assert components["role"] == "SUPPORT" and "workspace_id" in components["scope_rule"]
    assert events["role"] == "SUPPORT" and "workspace_id" in events["scope_rule"]

    excluded = {item["relation_name"] for item in mapping["excluded_relations"]}
    assert "report_registry" in excluded
    assert "ttl_artifact_integrity_records_v2.storage_key" in excluded
    assert "ttl_artifact_integrity_records_v2.manifest_json" in excluded
    assert "ttl_artifact_integrity_records_v2.producer_metadata_json" in excluded
    assert "ttl_artifact_integrity_events_v2.event_payload_json" in excluded

    projected = {field for item in relations.values() for field in item["projection_fields"]}
    assert projected.isdisjoint({
        "storage_key", "storage_version_id", "manifest_json",
        "manifest_signature_base64", "signing_key_id",
        "producer_metadata_json", "source_lineage_json",
        "component_path", "metadata_json", "event_payload_json",
    })


def test_composite_relations_have_explicit_parent_or_composite_scope_rules():
    investigation = _resolve("INVESTIGATION_CASE")
    inv_findings = next(x for x in investigation["source_relations"]
                        if x["relation_name"] == "ttl_investigation_findings_v2")
    assert "parent.workspace_id = authorized_workspace_id" in inv_findings["scope_rule"]

    membership = _resolve("WORKSPACE_MEMBERSHIP")
    versions = next(x for x in membership["source_relations"]
                    if x["relation_name"] == "workspace_access_profile_versions")
    assert "profile_type = 'custom'" in versions["scope_rule"]
    assert "authorized_workspace_id" in versions["scope_rule"]

    public_trust = _resolve("PUBLIC_TRUST_RECORD")
    artifact = next(x for x in public_trust["source_relations"]
                    if x["relation_name"] == "ttl_ptl_artifacts_v2")
    assert artifact["record_key"] == ["workspace_id", "artifact_id", "artifact_version"]


def test_every_projection_is_metadata_only_and_has_an_explicit_scope_rule():
    for code in EXPECTED_WORKSPACE_RECORD_TYPES:
        mapping = _resolve(code)
        for relation in mapping["source_relations"]:
            assert relation["scope_rule"].strip(), (code, relation["relation_name"])
            assert relation["record_key"], (code, relation["relation_name"])
            projected = set(relation["projection_fields"])
            assert not projected.intersection(FORBIDDEN_PROJECTION_FIELDS), (
                code, relation["relation_name"], projected.intersection(FORBIDDEN_PROJECTION_FIELDS)
            )
            assert "authorized_workspace_id" in relation["scope_rule"], (
                code, relation["relation_name"], relation["scope_rule"]
            )


def test_workspace_identity_never_projects_commercial_fields():
    mapping = _resolve("WORKSPACE_IDENTITY")
    relation = mapping["source_relations"][0]
    assert relation["record_key"] == ["id"]
    assert set(relation["projection_fields"]) == {
        "id", "name", "created_at", "updated_at"
    }


def test_shared_audit_contract_is_workspace_provenance_only():
    mapping = _resolve("WORKSPACE_AUDIT_EVENT")
    relation = mapping["source_relations"][0]
    assert relation["relation_name"] == "audit_events"
    assert "provenance_scope = 'WORKSPACE'" in relation["scope_rule"]
    assert "workspace_id = authorized_workspace_id" in relation["scope_rule"]
    assert not {"old_state", "new_state", "metadata_json"}.intersection(relation["projection_fields"])
    assert any("privileged-owner immutability" in note for note in mapping["safety_notes"])


def _mapping_relations(mapping):
    return {item["relation_name"]: item for item in mapping["source_relations"]}


def test_market_environment_workspace_mapping_is_complete_and_metadata_only():
    mapping = _resolve("MARKET_ENVIRONMENT_RECORD")
    assert mapping["mapping_status"] == "MAPPED_METADATA_ONLY"
    assert mapping["binding_status"] == "MATCH"
    assert mapping["activation_enabled"] is False

    relations = _mapping_relations(mapping)
    assert set(relations) == {
        "market_environment_analytics_batches",
        "market_environment_analytics_results",
        "market_environment_claim_context_snapshots",
        "market_environment_acquisition_runs",
        "market_environment_audit_events",
    }
    assert "requested_workspace_id IS NOT NULL" in relations["market_environment_acquisition_runs"]["scope_rule"]
    assert "provenance_scope = 'WORKSPACE'" in relations["market_environment_audit_events"]["scope_rule"]
    assert "authorized_workspace_id" in relations["market_environment_analytics_results"]["scope_rule"]
    assert "ucs_claims" in relations["market_environment_claim_context_snapshots"]["scope_rule"]

    excluded = {item["relation_name"] for item in mapping["excluded_relations"]}
    assert excluded == {
        "market_environment_connectors", "market_environment_datasets",
        "market_environment_observations", "market_environment_releases",
        "market_environment_series", "market_environment_sources",
        "market_environment_states", "market_environment_dimensions",
        "market_environment_indicators", "market_environment_state_scope_profiles",
    }
    projected = {field for item in relations.values() for field in item["projection_fields"]}
    forbidden = {
        "request_payload", "summary", "input_snapshot", "input_observation_ids",
        "methodology_metadata", "observation_references", "environment_state_references",
        "context_payload", "requested_series_codes", "request_fingerprint", "idempotency_key",
        "pagination_state", "run_metadata", "worker_id", "lease_expires_at",
        "next_attempt_at", "error_message", "error_code", "event_payload",
    }
    assert projected.isdisjoint(forbidden)


def test_public_trust_maps_all_workspace_relations_without_sensitive_payloads():
    mapping = _resolve("PUBLIC_TRUST_RECORD")
    assert mapping["mapping_status"] == "MAPPED_METADATA_ONLY"
    assert mapping["binding_status"] == "MATCH"
    assert mapping["activation_enabled"] is False

    relations = _mapping_relations(mapping)
    assert set(relations) == {
        "ttl_ptl_subjects_v2", "ttl_ptl_publications_v2", "ttl_ptl_artifacts_v2",
        "ttl_ptl_profile_configurations_v2", "ttl_ptl_publication_snapshots_v2",
        "ttl_ptl_subject_relationships_v2", "ttl_ptl_publication_disclosure_snapshots_v2",
        "ttl_ptl_publication_approvals_v2", "ttl_ptl_publication_revision_links_v2",
        "ttl_ptl_recipient_grants_v2", "ttl_ptl_recipient_grant_events_v2",
        "ttl_ptl_publication_governance_events_v2", "ttl_ptl_recipient_access_events_v2",
    }
    projected = {field for item in relations.values() for field in item["projection_fields"]}
    forbidden = {
        "display_name", "legal_name", "jurisdiction", "url", "description",
        "profile_sections_json", "snapshot_payload", "storage_key", "file_name",
        "source_lineage_json", "scope_json", "artifact_metadata_json",
        "disclosure_payload", "permitted_fields", "redacted_fields", "decision_reason",
        "revision_reason", "recipient_reference_sha256", "token_sha256", "reason",
        "event_payload",
    }
    assert projected.isdisjoint(forbidden)
    for relation in relations.values():
        assert "workspace_id" in relation["scope_rule"] or "workspace_id" in relation["relation_name"]