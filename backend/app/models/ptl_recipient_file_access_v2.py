"""Recipient-bound private PTL report distribution and legacy access audit records."""
from __future__ import annotations

from uuid import uuid4

from sqlalchemy import (
    CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, Integer, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID

from app.core.db import Base


class PTLArtifactAccessRequestV2(Base):
    """Immutable request binding one verified recipient to one artifact version."""

    __tablename__ = "ttl_ptl_artifact_access_requests_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "artifact_id", "artifact_version"],
            ["ttl_ptl_artifacts_v2.workspace_id", "ttl_ptl_artifacts_v2.artifact_id", "ttl_ptl_artifacts_v2.artifact_version"],
            ondelete="RESTRICT", name="fk_ptl_file_request_artifact_version_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "recipient_registration_id"],
            ["ttl_ptl_workspace_recipient_registrations_v2.workspace_id", "ttl_ptl_workspace_recipient_registrations_v2.registration_id"],
            ondelete="RESTRICT", name="fk_ptl_file_request_recipient_registration_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "publication_review_id"],
            ["ttl_ptl_report_publication_reviews_v2.workspace_id", "ttl_ptl_report_publication_reviews_v2.review_id"],
            ondelete="RESTRICT", name="fk_ptl_file_request_publication_review_v2",
        ),
        UniqueConstraint("workspace_id", "request_id", name="uq_ptl_file_request_workspace_id_v2"),
        CheckConstraint("artifact_version >= 1", name="ck_ptl_file_request_artifact_version_v2"),
        CheckConstraint("artifact_type IN ('ALLOCATOR_DUE_DILIGENCE_REPORT','EVIDENCE_BUNDLE')", name="ck_ptl_file_request_artifact_type_v2"),
        CheckConstraint("request_status IN ('PENDING_APPROVAL','APPROVED','REJECTED','CANCELLED','DIRECT_AUTHORIZED')", name="ck_ptl_file_request_status_v2"),
        CheckConstraint("length(btrim(purpose)) BETWEEN 1 AND 1000", name="ck_ptl_file_request_purpose_v2"),
        CheckConstraint("approver_user_id IS NULL OR approver_user_id <> requester_user_id", name="ck_ptl_file_request_independent_approver_v2"),
        CheckConstraint("(request_status <> 'DIRECT_AUTHORIZED') OR (publication_review_id IS NOT NULL AND approver_user_id IS NULL AND decided_at IS NULL)", name="ck_ptl_file_request_direct_publication_binding_v2"),
        Index("ix_ptl_file_request_workspace_status_v2", "workspace_id", "request_status", "created_at"),
    )

    request_id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    artifact_id = Column(PGUUID(as_uuid=True), nullable=False)
    artifact_version = Column(Integer, nullable=False)
    artifact_type = Column(String(48), nullable=False)
    recipient_registration_id = Column(PGUUID(as_uuid=True), nullable=False)
    publication_review_id = Column(PGUUID(as_uuid=True), nullable=True)
    requester_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    request_status = Column(String(24), nullable=False, server_default=text("'PENDING_APPROVAL'"))
    purpose = Column(String(1000), nullable=False)
    approver_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    decision_reason = Column(String(2000), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())


class PTLArtifactAccessGrantV2(Base):
    """One-time, recipient-bound file capability; only its SHA-256 token hash is stored."""

    __tablename__ = "ttl_ptl_artifact_access_grants_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "request_id"],
            ["ttl_ptl_artifact_access_requests_v2.workspace_id", "ttl_ptl_artifact_access_requests_v2.request_id"],
            ondelete="RESTRICT", name="fk_ptl_file_grant_request_v2",
        ),
        UniqueConstraint("workspace_id", "grant_id", name="uq_ptl_file_grant_workspace_id_v2"),
        UniqueConstraint("workspace_id", "request_id", name="uq_ptl_file_grant_request_v2"),
        UniqueConstraint("token_sha256", name="uq_ptl_file_grant_token_hash_v2"),
        CheckConstraint("length(token_sha256) = 64", name="ck_ptl_file_grant_token_hash_v2"),
        CheckConstraint("expires_at > created_at AND expires_at <= created_at + interval '15 minutes'", name="ck_ptl_file_grant_expiry_v2"),
        CheckConstraint("consumed_at IS NULL OR consumed_at <= expires_at", name="ck_ptl_file_grant_consumption_time_v2"),
        CheckConstraint("NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL)", name="ck_ptl_file_grant_terminal_state_v2"),
        Index("ix_ptl_file_grant_request_v2", "workspace_id", "request_id"),
    )

    grant_id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    request_id = Column(PGUUID(as_uuid=True), nullable=False)
    token_sha256 = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())


class PTLArtifactAccessEventV2(Base):
    """Append-only, hash-chained lifecycle and download audit events."""

    __tablename__ = "ttl_ptl_artifact_access_events_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "request_id"],
            ["ttl_ptl_artifact_access_requests_v2.workspace_id", "ttl_ptl_artifact_access_requests_v2.request_id"],
            ondelete="RESTRICT", name="fk_ptl_file_event_request_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "grant_id"],
            ["ttl_ptl_artifact_access_grants_v2.workspace_id", "ttl_ptl_artifact_access_grants_v2.grant_id"],
            ondelete="RESTRICT", name="fk_ptl_file_event_grant_v2",
        ),
        UniqueConstraint("workspace_id", "request_id", "event_sequence", name="uq_ptl_file_event_sequence_v2"),
        CheckConstraint("event_sequence >= 1", name="ck_ptl_file_event_sequence_v2"),
        CheckConstraint("event_type IN ('REQUESTED','APPROVED','REJECTED','CANCELLED','DISTRIBUTION_AUTHORIZED','GRANT_ISSUED','GRANT_REVOKED','DOWNLOAD_CONSUMED')", name="ck_ptl_file_event_type_v2"),
        CheckConstraint("length(event_sha256) = 64", name="ck_ptl_file_event_hash_v2"),
        CheckConstraint("previous_event_sha256 IS NULL OR length(previous_event_sha256) = 64", name="ck_ptl_file_event_previous_hash_v2"),
        Index("ix_ptl_file_event_request_v2", "workspace_id", "request_id", "event_sequence"),
    )

    event_id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False)
    request_id = Column(PGUUID(as_uuid=True), nullable=False)
    grant_id = Column(PGUUID(as_uuid=True), nullable=True)
    event_sequence = Column(Integer, nullable=False)
    event_type = Column(String(32), nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    event_payload = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    previous_event_sha256 = Column(String(64), nullable=True)
    event_sha256 = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())
