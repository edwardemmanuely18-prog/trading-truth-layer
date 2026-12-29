from pathlib import Path

import pytest
from sqlalchemy import CheckConstraint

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
        "evidence_version", "evidence_sha256", "created_by_user_id", "verified_by_user_id", "verified_at",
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


def test_recipient_event_model_allows_documentary_evidence_audit_events_and_versions():
    columns = set(PTLWorkspaceRecipientEventV2.__table__.columns.keys())
    assert {"evidence_source_type", "evidence_reference", "evidence_version", "evidence_sha256"} <= columns
    constraints = {constraint.name: constraint for constraint in PTLWorkspaceRecipientEventV2.__table__.constraints}
    event_type = constraints["ck_ttl_ptl_recipient_event_type_v2"]
    sql = str(event_type.sqltext)
    for event_type_name in ("EVIDENCE_ATTACHED", "EVIDENCE_ACCESSED", "EVIDENCE_REJECTED"):
        assert event_type_name in sql


def test_recipient_document_upload_validates_extension_mime_and_magic_bytes():
    from app.services.public_trust_layer_v2.services.recipient_registry_evidence_service import (
        MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES,
        inspect_recipient_identity_document,
    )
    from app.services.public_trust_layer_v2.services.publication_governance_service import (
        PTLGovernanceValidationError,
    )

    valid_pdf = b"%PDF-1.7\nminimal-registry-document\n%%EOF"
    result = inspect_recipient_identity_document(
        file_name="registry-extract.pdf",
        media_type="application/pdf",
        content=valid_pdf,
    )
    assert result["file_name"] == "registry-extract.pdf"
    assert result["media_type"] == "application/pdf"
    assert result["byte_length"] == len(valid_pdf)
    assert len(result["content_sha256"]) == 64

    with pytest.raises(PTLGovernanceValidationError, match="signature"):
        inspect_recipient_identity_document(
            file_name="registry-extract.pdf",
            media_type="application/pdf",
            content=b"not-a-pdf",
        )
    with pytest.raises(PTLGovernanceValidationError, match="media type"):
        inspect_recipient_identity_document(
            file_name="registry-extract.png",
            media_type="application/pdf",
            content=b"\\x89PNG\\r\\n\\x1a\\n",
        )
    with pytest.raises(PTLGovernanceValidationError, match="20 MiB"):
        inspect_recipient_identity_document(
            file_name="too-large.pdf",
            media_type="application/pdf",
            content=b"%PDF-1.7" + (b"x" * (MAX_RECIPIENT_IDENTITY_DOCUMENT_BYTES + 1)),
        )


def test_documentary_verification_contract_requires_explicit_human_attestation():
    from app.schemas.public_trust_layer_v2 import PTLRecipientRegistrationVerify

    base = {
        "identity_assurance_level": "DOCUMENTED",
        "evidence_source_type": "DOCUMENTARY_EVIDENCE",
        "evidence_reference": "CE-0123456789ABCDEF0123456789ABCDEF",
        "evidence_version": 1,
        "evidence_sha256": "a" * 64,
        "reason": "The original document was inspected and matched to the registered legal entity.",
    }
    defaulted = PTLRecipientRegistrationVerify(**base)
    assert defaulted.documentary_identity_attested is False
    attested = PTLRecipientRegistrationVerify(**base, documentary_identity_attested=True)
    assert attested.documentary_identity_attested is True

    with pytest.raises(Exception):
        PTLRecipientRegistrationVerify(
            **{**base, "evidence_source_type": "USER_SUPPLIED_HASH"},
            documentary_identity_attested=True,
        )


def test_recipient_documentary_schema_migration_is_additive_and_legacy_safe():
    sql_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "public_trust_layer_v2"
        / "sql"
        / "030_ptl_recipient_documentary_evidence_apply.sql"
    )
    sql = " ".join(sql_path.read_text(encoding="utf-8").lower().split())
    assert "add column if not exists evidence_version integer" in sql
    assert "evidence_attached" in sql
    assert "evidence_accessed" in sql
    assert "evidence_rejected" in sql
    assert "historical verified registrations may predate the evidence_version column" in sql
    assert "drop constraint if exists ck_ttl_ptl_recipient_registration_verified_evidence_v2" not in sql
    assert "delete from" not in sql
    assert "truncate" not in sql
    assert "br-wandering-sky-alilqrvr" in sql
    assert "br-round-dust-al1pfdjf" not in sql
    assert "delicate-cake-62865462" in sql


    postcheck_path = sql_path.with_name("031_ptl_recipient_documentary_evidence_postcheck_read_only.sql")
    postcheck = " ".join(postcheck_path.read_text(encoding="utf-8").lower().split())
    assert "begin transaction read only" in postcheck
    assert "evidence_version" in postcheck
    assert "neon_branch_id" in postcheck
    assert "neon.project_id" in postcheck
    assert "ck_ttl_ptl_recipient_event_type_v2" in postcheck
    assert "insert into" not in postcheck
    assert "update " not in postcheck
    assert "alter table" not in postcheck



def test_recipient_attestation_assurance_and_event_types_are_explicit():
    registration_constraints = {
        item.name: str(item.sqltext)
        for item in PTLWorkspaceRecipientRegistrationV2.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    event_constraints = {
        item.name: str(item.sqltext)
        for item in PTLWorkspaceRecipientEventV2.__table__.constraints
        if isinstance(item, CheckConstraint)
    }
    assert "APPROVER_ATTESTED" in registration_constraints["ck_ttl_ptl_recipient_registration_assurance_v2"]
    assert "GRANT_ATTESTED" in event_constraints["ck_ttl_ptl_recipient_event_type_v2"]


def test_external_grant_schema_requires_attestation_and_internal_grants_reject_it():
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from pydantic import ValidationError

    from app.schemas.public_trust_layer_v2 import PTLRecipientGrantCreate

    common = {
        "disclosure_snapshot_id": uuid4(),
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
    }
    with pytest.raises(ValidationError, match="explicit approver identity attestation"):
        PTLRecipientGrantCreate(
            **common,
            recipient_reference="PTLR-0123456789ABCDEF01234567",
        )

    attested = PTLRecipientGrantCreate(
        **common,
        recipient_reference="PTLR-0123456789ABCDEF01234567",
        recipient_identity_attested=True,
        recipient_attestation_reason="I matched the institution against the current registry.",
    )
    assert attested.recipient_identity_attested is True

    with pytest.raises(ValidationError, match="cannot carry external recipient identity attestation"):
        PTLRecipientGrantCreate(
            **common,
            recipient_user_id=42,
            recipient_identity_attested=True,
            recipient_attestation_reason="Not applicable to an internal member.",
        )


def test_grant_attestation_requires_independent_verification_and_preserves_evidence_chain():
    service = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "public_trust_layer_v2"
        / "services"
        / "recipient_registry_service.py"
    ).read_text(encoding="utf-8")
    attestation = service.split("def attest_recipient_registration_for_grant(", 1)[1].split(
        "def suspend_recipient_registration(", 1
    )[0]
    assert "if int(row.created_by_user_id) == int(actor_user_id):" in attestation
    assert 'if row.lifecycle_state != "VERIFIED":' in attestation
    assert 'row.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}' in attestation
    assert 'row.evidence_source_type not in {"EVIDENCE_REGISTRY", "DOCUMENTARY_EVIDENCE"}' in attestation
    assert 'row.lifecycle_state = "VERIFIED"' not in attestation
    assert 'row.identity_assurance_level = "APPROVER_ATTESTED"' not in attestation
    assert 'event_type="GRANT_ATTESTED"' in attestation
    assert 'evidence_source_type="APPROVER_ATTESTATION"' in attestation
    assert 'new_state=row.lifecycle_state' in attestation
    assert "_verify_registration_event_chain(events)" in attestation
    assert "event.evidence_sha256 == attestation_sha256" in attestation
    assert "db.flush()" in attestation and "db.commit()" not in attestation
    assert "db.rollback()" in attestation
