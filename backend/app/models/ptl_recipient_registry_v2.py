"""PTL canonical recipient identity and workspace registration persistence.

This module intentionally stores institutional identity only. It has no email,
phone, bearer-token, or other direct-contact fields. Workspace verification is
separate from the canonical entity record.
"""
from __future__ import annotations

from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from app.core.db import Base


class PTLRecipientEntityV2(Base):
    """Canonical institutional identity, shared independently of workspace grants."""

    __tablename__ = "ttl_ptl_recipient_entities_v2"
    __table_args__ = (
        UniqueConstraint("recipient_reference", name="uq_ttl_ptl_recipient_entity_reference_v2"),
        CheckConstraint("length(btrim(legal_name)) > 0", name="ck_ttl_ptl_recipient_entity_legal_name_v2"),
        CheckConstraint("length(btrim(institution_type)) > 0", name="ck_ttl_ptl_recipient_entity_type_v2"),
        CheckConstraint("recipient_reference ~ '^PTLR-[A-F0-9]{24}$'", name="ck_ttl_ptl_recipient_entity_reference_v2"),
        Index("ix_ttl_ptl_recipient_entity_legal_name_v2", func.lower(text("legal_name"))),
        Index(
            "uq_ttl_ptl_recipient_entity_external_registry_v2",
            func.lower(text("registry_authority")),
            func.upper(text("jurisdiction")),
            text("external_registry_reference"),
            unique=True,
            postgresql_where=text(
                "registry_authority IS NOT NULL AND jurisdiction IS NOT NULL "
                "AND external_registry_reference IS NOT NULL"
            ),
        ),
    )

    recipient_entity_id = Column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"), nullable=False,
    )
    recipient_reference = Column(
        String(29), nullable=False,
        default=lambda: "PTLR-" + uuid4().hex[:24].upper(),
        server_default=text("'PTLR-' || upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 24))"),
    )
    legal_name = Column(String(512), nullable=False)
    institution_type = Column(String(128), nullable=False)
    jurisdiction = Column(String(128), nullable=True)
    registry_authority = Column(String(256), nullable=True)
    external_registry_reference = Column(String(256), nullable=True)
    created_in_workspace_id = Column(
        Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False
    )
    created_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )


class PTLWorkspaceRecipientRegistrationV2(Base):
    """Workspace-specific approval to use a canonical recipient for an audience."""

    __tablename__ = "ttl_ptl_workspace_recipient_registrations_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["recipient_entity_id"],
            ["ttl_ptl_recipient_entities_v2.recipient_entity_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_recipient_registration_entity_v2",
        ),
        UniqueConstraint("workspace_id", "registration_id", name="uq_ttl_ptl_recipient_registration_workspace_id_v2"),
        UniqueConstraint(
            "workspace_id", "recipient_entity_id", "audience_class",
            name="uq_ttl_ptl_recipient_registration_audience_v2",
        ),
        CheckConstraint(
            "audience_class IN ('ALLOCATOR','REGULATOR','INDEPENDENT_AUDITOR',"
            "'MANAGEMENT_REPRESENTATIVE','INTERNAL_USER')",
            name="ck_ttl_ptl_recipient_registration_audience_v2",
        ),
        CheckConstraint(
            "lifecycle_state IN ('PENDING_VERIFICATION','VERIFIED','SUSPENDED','REVOKED')",
            name="ck_ttl_ptl_recipient_registration_state_v2",
        ),
        CheckConstraint(
            "identity_assurance_level IN ('DECLARED','DOCUMENTED','REGISTRY_CONFIRMED','APPROVER_ATTESTED')",
            name="ck_ttl_ptl_recipient_registration_assurance_v2",
        ),
        CheckConstraint(
            "verified_by_user_id IS NULL OR verified_by_user_id <> created_by_user_id",
            name="ck_ttl_ptl_recipient_registration_independent_verifier_v2",
        ),
        CheckConstraint(
            "lifecycle_state <> 'VERIFIED' OR (verified_by_user_id IS NOT NULL "
            "AND verified_at IS NOT NULL AND identity_assurance_level <> 'DECLARED' "
            "AND evidence_source_type IS NOT NULL AND evidence_reference IS NOT NULL "
            "AND evidence_sha256 IS NOT NULL AND length(evidence_sha256) = 64)",
            name="ck_ttl_ptl_recipient_registration_verified_evidence_v2",
        ),
        CheckConstraint(
            "evidence_sha256 IS NULL OR length(evidence_sha256) = 64",
            name="ck_ttl_ptl_recipient_registration_evidence_hash_v2",
        ),
        CheckConstraint("version_number >= 1", name="ck_ttl_ptl_recipient_registration_version_v2"),
        Index(
            "ix_ttl_ptl_recipient_registration_workspace_state_v2",
            "workspace_id", "lifecycle_state", "audience_class",
        ),
        Index(
            "ix_ttl_ptl_recipient_registration_entity_v2",
            "recipient_entity_id", "workspace_id",
        ),
    )

    registration_id = Column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"), nullable=False,
    )
    workspace_id = Column(
        Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False
    )
    recipient_entity_id = Column(PGUUID(as_uuid=True), nullable=False)
    audience_class = Column(String(32), nullable=False)
    lifecycle_state = Column(
        String(24), nullable=False, server_default=text("'PENDING_VERIFICATION'")
    )
    identity_assurance_level = Column(
        String(24), nullable=False, server_default=text("'DECLARED'")
    )
    evidence_source_type = Column(String(48), nullable=True)
    evidence_reference = Column(String(256), nullable=True)
    evidence_version = Column(Integer, nullable=True)
    evidence_sha256 = Column(String(64), nullable=True)
    created_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    verified_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    verified_at = Column(DateTime(timezone=True), nullable=True)
    suspended_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    version_number = Column(Integer, nullable=False, server_default=text("1"))
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )
    updated_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )


class PTLWorkspaceRecipientEventV2(Base):
    """Append-only, hash-chained history for recipient registration governance."""

    __tablename__ = "ttl_ptl_workspace_recipient_events_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "registration_id"],
            ["ttl_ptl_workspace_recipient_registrations_v2.workspace_id", "ttl_ptl_workspace_recipient_registrations_v2.registration_id"],
            ondelete="RESTRICT",
            name="fk_ttl_ptl_recipient_event_registration_v2",
        ),
        UniqueConstraint(
            "workspace_id", "registration_id", "event_sequence",
            name="uq_ttl_ptl_recipient_event_sequence_v2",
        ),
        CheckConstraint("event_sequence >= 1", name="ck_ttl_ptl_recipient_event_sequence_v2"),
        CheckConstraint(
            "event_type IN ('REGISTERED','VERIFICATION_SUBMITTED','VERIFIED','SUSPENDED','REACTIVATED','REVOKED','EVIDENCE_ATTACHED','EVIDENCE_ACCESSED','EVIDENCE_REJECTED','GRANT_ATTESTED')",
            name="ck_ttl_ptl_recipient_event_type_v2",
        ),
        CheckConstraint("length(event_sha256) = 64", name="ck_ttl_ptl_recipient_event_hash_v2"),
        CheckConstraint(
            "previous_event_sha256 IS NULL OR length(previous_event_sha256) = 64",
            name="ck_ttl_ptl_recipient_event_previous_hash_v2",
        ),
        Index(
            "ix_ttl_ptl_recipient_event_registration_v2",
            "workspace_id", "registration_id", "event_sequence",
        ),
    )

    event_id = Column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4,
        server_default=text("gen_random_uuid()"), nullable=False,
    )
    workspace_id = Column(Integer, nullable=False)
    registration_id = Column(PGUUID(as_uuid=True), nullable=False)
    event_sequence = Column(Integer, nullable=False)
    event_type = Column(String(32), nullable=False)
    previous_state = Column(String(24), nullable=True)
    new_state = Column(String(24), nullable=True)
    actor_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reason = Column(Text, nullable=False)
    evidence_source_type = Column(String(48), nullable=True)
    evidence_reference = Column(String(256), nullable=True)
    evidence_version = Column(Integer, nullable=True)
    evidence_sha256 = Column(String(64), nullable=True)
    previous_event_sha256 = Column(String(64), nullable=True)
    event_sha256 = Column(String(64), nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )
