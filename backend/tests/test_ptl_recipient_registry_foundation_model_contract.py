from pathlib import Path

from app.models.ptl_recipient_registry_v2 import (
    PTLRecipientEntityV2,
    PTLWorkspaceRecipientEventV2,
    PTLWorkspaceRecipientRegistrationV2,
)


def test_recipient_registry_tables_are_registered_with_expected_names():
    assert PTLRecipientEntityV2.__tablename__ == "ttl_ptl_recipient_entities_v2"
    assert PTLWorkspaceRecipientRegistrationV2.__tablename__ == "ttl_ptl_workspace_recipient_registrations_v2"
    assert PTLWorkspaceRecipientEventV2.__tablename__ == "ttl_ptl_workspace_recipient_events_v2"


def test_recipient_entity_has_no_direct_contact_fields():
    columns = set(PTLRecipientEntityV2.__table__.columns.keys())
    assert not {"email", "phone", "contact_email", "contact_phone"} & columns


def test_recipient_verification_is_workspace_scoped_and_independently_attested():
    columns = set(PTLWorkspaceRecipientRegistrationV2.__table__.columns.keys())
    assert {
        "workspace_id", "recipient_entity_id", "audience_class", "lifecycle_state",
        "identity_assurance_level", "evidence_source_type", "evidence_reference",
        "evidence_sha256", "created_by_user_id", "verified_by_user_id", "verified_at",
        "version_number",
    } <= columns
    constraints = {constraint.name for constraint in PTLWorkspaceRecipientRegistrationV2.__table__.constraints}
    assert "ck_ttl_ptl_recipient_registration_independent_verifier_v2" in constraints
    assert "ck_ttl_ptl_recipient_registration_verified_evidence_v2" in constraints


def test_recipient_governance_history_is_append_only_by_schema_contract():
    constraints = {constraint.name for constraint in PTLWorkspaceRecipientEventV2.__table__.constraints}
    assert "uq_ttl_ptl_recipient_event_sequence_v2" in constraints
    assert "ck_ttl_ptl_recipient_event_hash_v2" in constraints
    assert "ck_ttl_ptl_recipient_event_previous_hash_v2" in constraints


def test_recipient_entity_reads_require_origin_or_workspace_registration():
    sql_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "public_trust_layer_v2"
        / "sql"
        / "022_ptl_recipient_registry_foundation_apply.sql"
    )
    sql = " ".join(sql_path.read_text(encoding="utf-8").lower().split())

    assert "created_in_workspace_id = nullif(current_setting('ttl.workspace_id', true), '')::integer" in sql
    assert "exists ( select 1 from public.ttl_ptl_workspace_recipient_registrations_v2 as registration" in sql
    assert "registration.recipient_entity_id = ttl_ptl_recipient_entities_v2.recipient_entity_id" in sql
    assert "registration.workspace_id = nullif(current_setting('ttl.workspace_id', true), '')::integer" in sql
    assert "using (nullif(current_setting('ttl.workspace_id', true), '') is not null)" not in sql
