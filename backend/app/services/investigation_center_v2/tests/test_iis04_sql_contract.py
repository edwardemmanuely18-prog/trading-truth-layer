from pathlib import Path

SQL = Path(__file__).parents[1] / "sql" / "005_iis_evidence_coordination_preservation.sql"


def test_iis04_migration_is_additive_and_preserves_canonical_domain_ownership():
    sql = SQL.read_text(encoding="utf-8").lower()
    for token in [
        "begin;", "commit;", "ttl_iis_evidence_requirements_v2",
        "ttl_iis_evidence_links_v2", "ttl_iis_evidence_acquisition_requests_v2",
        "ttl_iis_preservation_records_v2", "ttl_iis_derived_artifact_requests_v2",
        "registered_source_metric_refs_json", "canonical_evidence_hash",
        "uq_iis_evidence_link_requirement_identity", "uq_iis_evidence_link_derived_identity",
        "trg_iis_evidence_requirement_payload_immutable",
        "trg_iis_evidence_link_immutable_update", "trg_iis_evidence_link_immutable_delete",
        "trg_iis_evidence_acquisition_payload_immutable",
        "trg_iis_preservation_identity_immutable", "trg_iis_derived_request_payload_immutable",
        "iec_institutional_profiles", "iec_institutional_system_connections",
    ]:
        assert token in sql
    assert "drop table" not in sql
    assert "delete from" not in sql
    assert "insert into v2_evidence_registry" not in sql


def test_iis04_migration_persists_only_registry_references_and_iec_intents():
    sql = SQL.read_text(encoding="utf-8").lower()
    assert "canonical_payload jsonb" not in sql
    assert "provenance_payload jsonb" not in sql
    assert "secret_reference" not in sql
    assert "credential_reference" not in sql
    assert "dispatch_performed_by_iis" not in sql
    assert "registered_source_metric_refs_json jsonb not null default '[]'::jsonb" in sql


def test_iis04_automated_correlation_overlay_is_additive_and_workspace_scoped():
    overlay = SQL.with_name("019_iis04_iec_auto_correlation_v1.sql")
    sql = overlay.read_text(encoding="utf-8").lower()
    for token in [
        "begin;", "commit;", "ttl_iis_evidence_acquisition_requests_v2",
        "group by workspace_id, correlation_id",
        "group by workspace_id, iec_request_id",
        "uq_iis_iec_acquisition_workspace_correlation",
        "uq_iis_iec_acquisition_workspace_external_request",
        "where iec_request_id is not null",
    ]:
        assert token in sql
    assert "drop table" not in sql
    assert "delete from" not in sql
    assert "update " not in sql
