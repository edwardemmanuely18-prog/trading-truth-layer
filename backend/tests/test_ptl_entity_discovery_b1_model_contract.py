from __future__ import annotations

from pathlib import Path
import re

from app.models.ptl_entity_discovery_v2 import (
    PTLEntityDiscoveryRunV2,
    PTLEntityDiscoveryCandidateV2,
    PTLEntitySourceIdentifierV2,
    PTLEntityEvidenceObservationV2,
    PTLSourceRelationshipObservationV2,
    PTLEntityDiscoveryDecisionV2,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SQL_ROOT = BACKEND_ROOT / "app" / "services" / "public_trust_layer_v2" / "sql"


def _constraint_names(model) -> set[str]:
    return {constraint.name for constraint in model.__table__.constraints if constraint.name}


def test_b1_registers_exactly_six_ptl_discovery_persistence_models():
    models = (
        PTLEntityDiscoveryRunV2,
        PTLEntityDiscoveryCandidateV2,
        PTLEntitySourceIdentifierV2,
        PTLEntityEvidenceObservationV2,
        PTLSourceRelationshipObservationV2,
        PTLEntityDiscoveryDecisionV2,
    )
    assert {model.__tablename__ for model in models} == {
        "ttl_ptl_entity_discovery_runs_v2",
        "ttl_ptl_entity_discovery_candidates_v2",
        "ttl_ptl_entity_source_identifiers_v2",
        "ttl_ptl_entity_evidence_observations_v2",
        "ttl_ptl_source_relationship_observations_v2",
        "ttl_ptl_entity_discovery_decisions_v2",
    }


def test_native_identity_namespace_excludes_connection_id():
    table = PTLEntitySourceIdentifierV2.__table__
    identity_unique = next(
        constraint for constraint in table.constraints
        if constraint.name == "uq_ttl_ptl_ed_identifier_native_v2"
    )
    assert tuple(column.name for column in identity_unique.columns) == (
        "workspace_id",
        "institutional_profile_id",
        "entity_kind",
        "source_namespace_key",
        "native_entity_id_sha256",
    )
    assert "connection_id" not in table.columns


def test_evidence_observation_keeps_registry_references_not_raw_evidence_payloads():
    columns = set(PTLEntityEvidenceObservationV2.__table__.columns.keys())
    assert {
        "canonical_evidence_id",
        "evidence_version",
        "evidence_hash",
        "source_record_type",
        "source_record_id",
        "source_field_path",
        "source_field_value",
        "value_fingerprint",
        "observation_fingerprint",
        "connection_id",
    } <= columns
    assert not {"canonical_payload", "raw_payload", "provenance_payload", "metadata_payload"} & columns


def test_source_relationship_type_remains_nullable_and_separate_from_ptl_relationships():
    table = PTLSourceRelationshipObservationV2.__table__
    assert table.columns["relationship_type_raw"].nullable is True
    assert "relationship_type" not in table.columns
    assert "source_relationship_id" in table.columns
    assert "source_relationship_observation_id" in table.columns


def test_decision_ledger_has_no_update_or_delete_fields():
    columns = set(PTLEntityDiscoveryDecisionV2.__table__.columns.keys())
    assert {"decision_id", "decision_type", "rationale", "decided_by_user_id", "created_at"} <= columns
    assert not {"updated_at", "updated_by_user_id"} & columns


def test_neon_apply_script_enforces_workspace_actor_and_append_only_controls():
    migration = (SQL_ROOT / "021_ptl_entity_discovery_b1_apply.sql").read_text(encoding="utf-8")
    for table_name in (
        "ttl_ptl_entity_discovery_runs_v2",
        "ttl_ptl_entity_discovery_candidates_v2",
        "ttl_ptl_entity_source_identifiers_v2",
        "ttl_ptl_entity_evidence_observations_v2",
        "ttl_ptl_source_relationship_observations_v2",
        "ttl_ptl_entity_discovery_decisions_v2",
    ):
        assert f"'{table_name}'" in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "t || '_workspace_v2'" in migration
    assert "current_setting('ttl.workspace_id', true)" in migration
    assert "current_setting('ttl.user_id', true)" in migration
    assert "ttl_ptl_ed_evidence_append_only_v2" in migration
    assert "ttl_ptl_ed_source_rel_append_only_v2" in migration
    assert "ttl_ptl_ed_decision_append_only_v2" in migration
    assert "ttl_ptl_ed_validate_registry_reference_v2" in migration
    assert "PTL_ENTITY_DISCOVERY_REGISTRY_REFERENCE_MISMATCH" in migration
    assert "ttl_ptl_ed_validate_identifier_candidate_v2" in migration
    assert "PTL_ENTITY_DISCOVERY_B1_RUNTIME_ROLE_BYPASSES_RLS" in migration
    assert "PTL_ENTITY_DISCOVERY_B1_PARENT_KEY_CONTRACT_MISMATCH" in migration
    assert "PTL_ENTITY_DISCOVERY_IDENTIFIER_CANDIDATE_KIND_MISMATCH" in migration


def test_postcheck_enumerates_all_six_tables_including_source_relationship_observations():
    postcheck = (SQL_ROOT / "022_ptl_entity_discovery_b1_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "tablename IN (" in postcheck
    assert "ttl_ptl_source_relationship_observations_v2" in postcheck


def test_preflight_and_postcheck_are_read_only_select_scripts():
    preflight = (SQL_ROOT / "020_ptl_entity_discovery_b1_preflight_read_only.sql").read_text(encoding="utf-8").upper()
    postcheck = (SQL_ROOT / "022_ptl_entity_discovery_b1_postcheck_read_only.sql").read_text(encoding="utf-8").upper()
    for script in (preflight, postcheck):
        assert "SELECT" in script
        assert not re.search(r"^\s*(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)\b", script, re.MULTILINE)
