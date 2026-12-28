from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint,
    BigInteger, LargeBinary, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

from app.core.db import Base


class FeedbackCategoryV1(Base):
    __tablename__ = "ttl_feedback_categories_v1"
    __table_args__ = (
        UniqueConstraint("category_kind", "code", name="uq_ttl_feedback_category_kind_code_v1"),
    )
    category_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    category_kind = Column(String(24), nullable=False)
    code = Column(String(64), nullable=False)
    display_name = Column(String(120), nullable=False)
    description = Column(String(500), nullable=False, server_default=text("''"))
    is_active = Column(Boolean, nullable=False, server_default=text("true"))
    sort_order = Column(Integer, nullable=False, server_default=text("100"))
    effective_from = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    effective_to = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackItemV1(Base):
    __tablename__ = "ttl_feedback_items_v1"
    __table_args__ = (
        UniqueConstraint("feedback_id", "workspace_id", name="uq_ttl_feedback_item_workspace_identity_v1"),
        UniqueConstraint("workspace_id", "submitter_user_id", "idempotency_key", name="uq_ttl_feedback_item_idempotency_v1"),
        ForeignKeyConstraint(
            ["workspace_id", "submitter_user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            name="fk_ttl_feedback_item_submitter_membership_v1",
        ),
        CheckConstraint("sentiment_code IN ('positive','negative','neutral','mixed','unspecified')", name="ck_ttl_feedback_item_sentiment_v1"),
        CheckConstraint("visibility IN ('PRIVATE','WORKSPACE_SHARED')", name="ck_ttl_feedback_item_visibility_v1"),
        CheckConstraint("workflow_status IN ('RECEIVED','TRIAGE','UNDER_REVIEW','INVESTIGATION','AWAITING_SUBMITTER','ACTION_TRACKING','RESOLVED','DUPLICATE','CLOSED')", name="ck_ttl_feedback_item_status_v1"),
        CheckConstraint("user_reported_impact IS NULL OR user_reported_impact IN ('LOW','MEDIUM','HIGH','CRITICAL')", name="ck_ttl_feedback_item_impact_v1"),
        CheckConstraint("internal_severity IS NULL OR internal_severity IN ('P0','P1','P2','P3')", name="ck_ttl_feedback_item_severity_v1"),
        CheckConstraint("internal_priority IS NULL OR internal_priority IN ('P0','P1','P2','P3')", name="ck_ttl_feedback_item_priority_v1"),
        CheckConstraint("decision_visibility IN ('HIDDEN','SUMMARY_ONLY','FULL_APPROVED')", name="ck_ttl_feedback_item_decision_visibility_v1"),
        CheckConstraint("contact_channel IN ('IN_APP','EMAIL_OPT_IN')", name="ck_ttl_feedback_item_contact_channel_v1"),
        CheckConstraint("row_version >= 1", name="ck_ttl_feedback_item_version_v1"),
        CheckConstraint("length(btrim(title)) BETWEEN 1 AND 160", name="ck_ttl_feedback_item_title_v1"),
        CheckConstraint("length(btrim(description)) BETWEEN 1 AND 10000", name="ck_ttl_feedback_item_description_v1"),
        CheckConstraint("jsonb_typeof(safe_context_json)='object' AND octet_length(safe_context_json::text) <= 8192", name="ck_ttl_feedback_item_safe_context_v1"),
        CheckConstraint("length(btrim(form_version)) BETWEEN 1 AND 16", name="ck_ttl_feedback_item_form_version_v1"),
        CheckConstraint("jsonb_typeof(form_answers_json)='object' AND octet_length(form_answers_json::text) <= 65536", name="ck_ttl_feedback_item_form_answers_v1"),
        Index("ix_ttl_feedback_items_submitter_created_v1", "workspace_id", "submitter_user_id", "created_at"),
        Index("ix_ttl_feedback_items_queue_v1", "workflow_status", "internal_priority", "updated_at"),
        Index("ix_ttl_feedback_items_product_area_v1", "workspace_id", "product_area_code", "created_at"),
    )
    feedback_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False)
    submitter_user_id = Column(Integer, nullable=False)
    public_reference = Column(String(32), nullable=False, unique=True)
    idempotency_key = Column(String(128), nullable=False)
    feedback_type_code = Column(String(64), nullable=False)
    sentiment_code = Column(String(32), nullable=False, server_default=text("'unspecified'"))
    product_area_code = Column(String(64), nullable=False)
    title = Column(String(160), nullable=False)
    description = Column(Text, nullable=False)
    form_version = Column(String(16), nullable=False, server_default=text("'1.0'"))
    form_answers_json = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    expected_outcome = Column(Text, nullable=True)
    actual_outcome = Column(Text, nullable=True)
    reproduction_steps = Column(Text, nullable=True)
    frequency_code = Column(String(32), nullable=True)
    user_impact = Column(Text, nullable=True)
    visibility = Column(String(24), nullable=False, server_default=text("'PRIVATE'"))
    workflow_status = Column(String(32), nullable=False, server_default=text("'RECEIVED'"))
    user_reported_impact = Column(String(24), nullable=True)
    internal_severity = Column(String(8), nullable=True)
    internal_priority = Column(String(8), nullable=True)
    assigned_team_code = Column(String(64), nullable=True)
    customer_status_label = Column(String(40), nullable=False, server_default=text("'Received'"))
    customer_status_summary = Column(String(500), nullable=True)
    customer_decision_code = Column(String(32), nullable=True)
    customer_decision_rationale = Column(String(1000), nullable=True)
    decision_visibility = Column(String(24), nullable=False, server_default=text("'HIDDEN'"))
    allow_contact = Column(Boolean, nullable=False, server_default=text("true"))
    contact_channel = Column(String(16), nullable=False, server_default=text("'IN_APP'"))
    route_key = Column(String(160), nullable=True)
    release_identifier = Column(String(80), nullable=True)
    safe_context_json = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    row_version = Column(Integer, nullable=False, server_default=text("1"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)


class FeedbackMessageV1(Base):
    __tablename__ = "ttl_feedback_messages_v1"
    __table_args__ = (
        ForeignKeyConstraint(["feedback_id", "workspace_id"], ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"], name="fk_ttl_feedback_message_item_v1"),
        CheckConstraint("author_kind IN ('CUSTOMER','TTL_STAFF','SYSTEM')", name="ck_ttl_feedback_message_author_kind_v1"),
        CheckConstraint("visibility_class IN ('CUSTOMER_VISIBLE','INTERNAL_ONLY')", name="ck_ttl_feedback_message_visibility_v1"),
        CheckConstraint("length(btrim(body_text)) BETWEEN 1 AND 10000", name="ck_ttl_feedback_message_body_v1"),
        Index("ix_ttl_feedback_messages_item_created_v1", "workspace_id", "feedback_id", "created_at"),
    )
    message_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    author_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    author_kind = Column(String(24), nullable=False)
    visibility_class = Column(String(24), nullable=False)
    body_text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackEventV1(Base):
    __tablename__ = "ttl_feedback_events_v1"
    __table_args__ = (
        ForeignKeyConstraint(["feedback_id", "workspace_id"], ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"], name="fk_ttl_feedback_event_item_v1"),
        CheckConstraint("actor_kind IN ('CUSTOMER','TTL_STAFF','SYSTEM')", name="ck_ttl_feedback_event_actor_v1"),
        CheckConstraint("visibility_class IN ('CUSTOMER_VISIBLE','INTERNAL_ONLY')", name="ck_ttl_feedback_event_visibility_v1"),
        CheckConstraint("jsonb_typeof(safe_metadata_json)='object' AND octet_length(safe_metadata_json::text) <= 4096", name="ck_ttl_feedback_event_metadata_v1"),
        Index("ix_ttl_feedback_events_item_created_v1", "workspace_id", "feedback_id", "occurred_at"),
    )
    event_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    event_code = Column(String(64), nullable=False)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    actor_kind = Column(String(24), nullable=False)
    from_status = Column(String(32), nullable=True)
    to_status = Column(String(32), nullable=True)
    visibility_class = Column(String(24), nullable=False, server_default=text("'INTERNAL_ONLY'"))
    safe_metadata_json = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    correlation_id = Column(String(128), nullable=True)
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackAssignmentV1(Base):
    __tablename__ = "ttl_feedback_assignments_v1"
    __table_args__ = (
        ForeignKeyConstraint(["feedback_id", "workspace_id"], ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"], name="fk_ttl_feedback_assignment_item_v1"),
        CheckConstraint("assigned_user_id IS NOT NULL OR assigned_team_code IS NOT NULL", name="ck_ttl_feedback_assignment_owner_v1"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="ck_ttl_feedback_assignment_interval_v1"),
        Index("uq_ttl_feedback_assignment_active_v1", "feedback_id", unique=True, postgresql_where=text("effective_to IS NULL")),
    )
    assignment_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    assigned_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    assigned_team_code = Column(String(64), nullable=True)
    assigned_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    assignment_reason = Column(String(1000), nullable=False)
    effective_from = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    effective_to = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackDecisionV1(Base):
    __tablename__ = "ttl_feedback_decisions_v1"
    __table_args__ = (
        ForeignKeyConstraint(["feedback_id", "workspace_id"], ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"], name="fk_ttl_feedback_decision_item_v1"),
        CheckConstraint("decision_code IN ('UNDECIDED','ACCEPTED','PLANNED','DEFERRED','DECLINED','CANNOT_REPRODUCE','OUT_OF_SCOPE','DUPLICATE')", name="ck_ttl_feedback_decision_code_v1"),
        CheckConstraint("decision_version >= 1", name="ck_ttl_feedback_decision_version_v1"),
        UniqueConstraint("feedback_id", "decision_version", name="uq_ttl_feedback_decision_item_version_v1"),
    )
    decision_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    decision_code = Column(String(32), nullable=False)
    internal_rationale = Column(Text, nullable=False)
    customer_rationale = Column(String(1000), nullable=True)
    customer_visible = Column(Boolean, nullable=False, server_default=text("false"))
    decided_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    supersedes_decision_id = Column(UUID(as_uuid=True), ForeignKey("ttl_feedback_decisions_v1.decision_id"), nullable=True)
    decision_version = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackLinkV1(Base):
    __tablename__ = "ttl_feedback_links_v1"
    __table_args__ = (
        ForeignKeyConstraint(
            ["feedback_id", "workspace_id"],
            ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"],
            name="fk_ttl_feedback_link_item_v1",
        ),
        CheckConstraint(
            "link_kind IN ('ENGINEERING','INCIDENT','ROADMAP','RELEASE','PULL_REQUEST','DEPLOYMENT','DOCUMENTATION')",
            name="ck_ttl_feedback_link_kind_v1",
        ),
        CheckConstraint(
            "link_status IN ('ACTIVE','RETIRED')",
            name="ck_ttl_feedback_link_status_v1",
        ),
        CheckConstraint(
            "(link_status='ACTIVE' AND retired_at IS NULL) OR (link_status='RETIRED' AND retired_at IS NOT NULL)",
            name="ck_ttl_feedback_link_retired_v1",
        ),
        CheckConstraint(
            "target_system IN ('github','linear','jira','azure_devops','internal','other')",
            name="ck_ttl_feedback_link_target_system_v1",
        ),
        CheckConstraint(
            "length(btrim(target_reference)) BETWEEN 1 AND 256",
            name="ck_ttl_feedback_link_target_reference_v1",
        ),
        CheckConstraint(
            "target_uri IS NULL OR (left(target_uri,8)='https://' AND target_uri !~ '[[:space:]]')",
            name="ck_ttl_feedback_link_target_uri_v1",
        ),
        Index(
            "uq_ttl_feedback_link_active_target_v1",
            "feedback_id", "workspace_id", "link_kind", "target_system", "target_reference",
            unique=True,
            postgresql_where=text("link_status='ACTIVE'"),
        ),
    )
    link_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    link_kind = Column(String(24), nullable=False)
    target_system = Column(String(64), nullable=False)
    target_reference = Column(String(256), nullable=False)
    target_uri = Column(Text, nullable=True)
    link_status = Column(String(16), nullable=False, server_default=text("'ACTIVE'"))
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    retired_at = Column(DateTime(timezone=True), nullable=True)


class FeedbackAttachmentV1(Base):
    __tablename__ = "ttl_feedback_attachments_v1"
    __table_args__ = (
        ForeignKeyConstraint(
            ["feedback_id", "workspace_id"],
            ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"],
            name="fk_ttl_feedback_attachment_item_v1",
        ),
        CheckConstraint("byte_length BETWEEN 1 AND 10485760", name="ck_ttl_feedback_attachment_bytes_v1"),
        CheckConstraint("sha256_hex ~ '^[0-9a-f]{64}$'", name="ck_ttl_feedback_attachment_hash_v1"),
        CheckConstraint(
            "scan_status IN ('PENDING','QUARANTINED','CLEAN','REJECTED','ERROR','EXPIRED','PURGED')",
            name="ck_ttl_feedback_attachment_scan_v1",
        ),
        CheckConstraint(
            "retention_state IN ('UNSET','ACTIVE','PURGE_PENDING','PURGED','LEGAL_HOLD')",
            name="ck_ttl_feedback_attachment_retention_v1",
        ),
        CheckConstraint(
            "scan_status <> 'CLEAN' OR (retention_policy_code IS NOT NULL AND retention_duration_days BETWEEN 1 AND 36500 AND retention_state IN ('ACTIVE','PURGE_PENDING','PURGED','LEGAL_HOLD'))",
            name="ck_ttl_feedback_attachment_clean_retention_v1",
        ),
        CheckConstraint(
            "media_type IN ('image/png','image/jpeg','image/webp','application/pdf','text/plain','text/csv')",
            name="ck_ttl_feedback_attachment_media_type_v1",
        ),
        CheckConstraint(
            "(scan_status IN ('QUARANTINED','CLEAN') AND uploaded_at IS NOT NULL AND storage_version_id IS NOT NULL) OR scan_status NOT IN ('QUARANTINED','CLEAN')",
            name="ck_ttl_feedback_attachment_uploaded_version_v1",
        ),
        CheckConstraint(
            "(scan_status='QUARANTINED' AND opaque_storage_key LIKE 'feedback/quarantine/%') OR (scan_status IN ('CLEAN','PURGED') AND opaque_storage_key LIKE 'feedback/clean/%') OR scan_status NOT IN ('QUARANTINED','CLEAN','PURGED')",
            name="ck_ttl_feedback_attachment_storage_class_v1",
        ),
        CheckConstraint(
            "opaque_storage_key = 'feedback/quarantine/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text OR opaque_storage_key = 'feedback/clean/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text",
            name="ck_ttl_feedback_attachment_opaque_key_v1",
        ),
        CheckConstraint("upload_expires_at > created_at", name="ck_ttl_feedback_attachment_upload_expiry_v1"),
        CheckConstraint(
            "visibility_class IN ('CUSTOMER_VISIBLE','INTERNAL_ONLY','SECURITY_RESTRICTED')",
            name="ck_ttl_feedback_attachment_visibility_v1",
        ),
        Index("ix_ttl_feedback_attachment_item_created_v1", "workspace_id", "feedback_id", "created_at"),
        Index("ix_ttl_feedback_attachment_retention_v1", "retention_state", "retention_expires_at"),
    )
    attachment_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    uploaded_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    opaque_storage_key = Column(String(512), nullable=False, unique=True)
    original_filename = Column(String(255), nullable=False)
    media_type = Column(String(160), nullable=False)
    byte_length = Column(BigInteger, nullable=False)
    sha256_hex = Column(String(64), nullable=False)
    scan_status = Column(String(16), nullable=False, server_default=text("'PENDING'"))
    visibility_class = Column(String(24), nullable=False, server_default=text("'CUSTOMER_VISIBLE'"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    upload_expires_at = Column(DateTime(timezone=True), nullable=False)
    uploaded_at = Column(DateTime(timezone=True), nullable=True)
    storage_version_id = Column(String(512), nullable=True)
    scanned_at = Column(DateTime(timezone=True), nullable=True)
    retention_policy_code = Column(String(64), nullable=True)
    retention_duration_days = Column(Integer, nullable=True)
    retention_expires_at = Column(DateTime(timezone=True), nullable=True)
    retention_state = Column(String(24), nullable=False, server_default=text("'UNSET'"))


class FeedbackPlatformAccessGrantV1(Base):
    __tablename__ = "ttl_feedback_platform_access_grants_v1"
    __table_args__ = (
        CheckConstraint("capability_code IN ('feedback.triage','feedback.assign','feedback.investigate','feedback.decide','feedback.respond','feedback.manage','feedback.analytics.read','feedback.security.read','feedback.security.manage','feedback.access.manage')", name="ck_ttl_feedback_platform_capability_v1"),
        CheckConstraint("grant_status IN ('PENDING','ACTIVE','REVOKED','EXPIRED','REJECTED')", name="ck_ttl_feedback_platform_status_v1"),
        CheckConstraint("capability_code NOT IN ('feedback.security.read','feedback.security.manage','feedback.access.manage') OR grant_status <> 'ACTIVE' OR (approved_by_user_id IS NOT NULL AND approved_by_user_id <> requested_by_user_id)", name="ck_ttl_feedback_platform_dual_control_v1"),
        CheckConstraint("grant_status <> 'ACTIVE' OR (approved_by_user_id IS NOT NULL AND approved_by_user_id <> requested_by_user_id AND decided_by_user_id IS NOT NULL AND decided_by_user_id <> requested_by_user_id AND decided_at IS NOT NULL AND decision_reason IS NOT NULL AND length(btrim(decision_reason)) BETWEEN 10 AND 1000 AND expires_at IS NOT NULL AND revoked_at IS NULL AND revoked_by_user_id IS NULL AND revocation_reason IS NULL)", name="ck_ttl_feedback_platform_active_independent_v2"),
        CheckConstraint("grant_status <> 'PENDING' OR (approved_by_user_id IS NULL AND decided_by_user_id IS NULL AND decided_at IS NULL AND decision_reason IS NULL AND expires_at IS NULL AND revoked_at IS NULL AND revoked_by_user_id IS NULL AND revocation_reason IS NULL)", name="ck_ttl_feedback_platform_pending_undecided_v2"),
        CheckConstraint("grant_status <> 'REJECTED' OR (approved_by_user_id IS NULL AND decided_by_user_id IS NOT NULL AND decided_by_user_id <> requested_by_user_id AND decided_at IS NOT NULL AND decision_reason IS NOT NULL AND length(btrim(decision_reason)) BETWEEN 10 AND 1000 AND expires_at IS NULL AND revoked_at IS NULL AND revoked_by_user_id IS NULL AND revocation_reason IS NULL)", name="ck_ttl_feedback_platform_rejected_decided_v2"),
        CheckConstraint("grant_status <> 'REVOKED' OR (revoked_by_user_id IS NOT NULL AND revoked_by_user_id <> user_id AND revocation_reason IS NOT NULL AND length(btrim(revocation_reason)) BETWEEN 10 AND 1000)", name="ck_ttl_feedback_platform_revoked_reason_v2"),
        CheckConstraint("expires_at IS NULL OR expires_at > effective_from", name="ck_ttl_feedback_platform_expiry_v1"),
        CheckConstraint("(grant_status='REVOKED' AND revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL) OR grant_status<>'REVOKED'", name="ck_ttl_feedback_platform_revocation_v1"),
        CheckConstraint("row_version >= 1", name="ck_ttl_feedback_platform_version_v1"),
        Index("uq_ttl_feedback_platform_active_grant_v1", "user_id", "capability_code", unique=True, postgresql_where=text("grant_status='ACTIVE'")),
        Index("uq_ttl_feedback_platform_pending_grant_v2", "user_id", "capability_code", unique=True, postgresql_where=text("grant_status='PENDING'")),
    )
    grant_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    capability_code = Column(String(64), nullable=False)
    grant_status = Column(String(16), nullable=False, server_default=text("'PENDING'"))
    requested_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, server_default=text("NULL"))
    decided_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, server_default=text("NULL"))
    decided_at = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))
    decision_reason = Column(String(1000), nullable=True, server_default=text("NULL"))
    reason = Column(String(1000), nullable=False)
    effective_from = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))
    revoked_at = Column(DateTime(timezone=True), nullable=True, server_default=text("NULL"))
    revoked_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, server_default=text("NULL"))
    revocation_reason = Column(String(1000), nullable=True, server_default=text("NULL"))
    row_version = Column(Integer, nullable=False, server_default=text("1"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackSecurityPayloadV1(Base):
    __tablename__ = "ttl_feedback_security_payloads_v1"
    __table_args__ = (
        ForeignKeyConstraint(["feedback_id", "workspace_id"], ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"], name="fk_ttl_feedback_security_item_v1"),
        CheckConstraint("octet_length(payload_ciphertext) BETWEEN 1 AND 1048576", name="ck_ttl_feedback_security_ciphertext_v1"),
        CheckConstraint("length(btrim(encryption_key_reference)) BETWEEN 1 AND 128", name="ck_ttl_feedback_security_keyref_v1"),
    )
    feedback_id = Column(UUID(as_uuid=True), primary_key=True)
    workspace_id = Column(Integer, nullable=False)
    payload_ciphertext = Column(LargeBinary, nullable=False)
    encryption_key_reference = Column(String(128), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackSatisfactionV1(Base):
    """Immutable customer satisfaction response for a resolved feedback item."""

    __tablename__ = "ttl_feedback_satisfaction_v1"
    __table_args__ = (
        ForeignKeyConstraint(
            ["feedback_id", "workspace_id"],
            ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"],
            name="fk_ttl_feedback_satisfaction_item_v1",
        ),
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_ttl_feedback_satisfaction_rating_v1"),
        CheckConstraint(
            "comment IS NULL OR length(btrim(comment)) BETWEEN 1 AND 2000",
            name="ck_ttl_feedback_satisfaction_comment_v1",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 16 AND 128 AND idempotency_key !~ '[^A-Za-z0-9._:-]'",
            name="ck_ttl_feedback_satisfaction_idempotency_v1",
        ),
        UniqueConstraint("feedback_id", name="uq_ttl_feedback_satisfaction_item_v1"),
        UniqueConstraint(
            "workspace_id", "submitter_user_id", "idempotency_key",
            name="uq_ttl_feedback_satisfaction_idempotency_v1",
        ),
        Index(
            "ix_ttl_feedback_satisfaction_workspace_submitted_v1",
            "workspace_id", "submitted_at",
        ),
    )
    satisfaction_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    submitter_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    rating = Column(Integer, nullable=False)
    is_helpful = Column(Boolean, nullable=True)
    comment = Column(Text, nullable=True)
    idempotency_key = Column(String(128), nullable=False)
    submitted_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FeedbackAIAssessmentV1(Base):
    __tablename__ = "ttl_feedback_ai_assessments_v1"
    __table_args__ = (
        ForeignKeyConstraint(["feedback_id", "workspace_id"], ["ttl_feedback_items_v1.feedback_id", "ttl_feedback_items_v1.workspace_id"], name="fk_ttl_feedback_ai_item_v1"),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="ck_ttl_feedback_ai_confidence_v1"),
        CheckConstraint("review_state IN ('PENDING_HUMAN','CONFIRMED','REJECTED','SUPERSEDED')", name="ck_ttl_feedback_ai_review_state_v1"),
        CheckConstraint("jsonb_typeof(assessment_payload_json)='object' AND octet_length(assessment_payload_json::text) <= 16384", name="ck_ttl_feedback_ai_payload_v1"),
        UniqueConstraint(
            "workspace_id", "feedback_id", "model_identifier", "prompt_version",
            name="uq_ttl_feedback_ai_item_model_prompt_v1",
        ),
    )
    assessment_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    feedback_id = Column(UUID(as_uuid=True), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    model_identifier = Column(String(128), nullable=False)
    prompt_version = Column(String(64), nullable=False)
    suggested_type_code = Column(String(64), nullable=True)
    suggested_sentiment_code = Column(String(32), nullable=True)
    suggested_product_area_code = Column(String(64), nullable=True)
    confidence = Column(Numeric(5, 4), nullable=True)
    summary_text = Column(String(2000), nullable=True)
    similar_feedback_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'::uuid[]"))
    assessment_payload_json = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    review_state = Column(String(24), nullable=False, server_default=text("'PENDING_HUMAN'"))
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PlatformFeedbackNotificationV2(Base):
    """Platform-level notification copy for an authorized TTL staff recipient.

    Customer workspace membership is not implied. RLS binds each read/update to
    the authenticated platform user and verified TTL staff-access context.
    """

    __tablename__ = "ttl_platform_notifications_v2"
    __table_args__ = (
        UniqueConstraint(
            "source_domain", "source_event_id", "recipient_user_id",
            name="uq_ttl_platform_notification_source_recipient_v2",
        ),
        CheckConstraint("source_domain = 'feedback_centre'", name="ck_ttl_platform_notification_source_domain_v2"),
        CheckConstraint("source_event_type = 'FEEDBACK_SUBMITTED'", name="ck_ttl_platform_notification_event_type_v2"),
        CheckConstraint("source_entity_type = 'feedback_item'", name="ck_ttl_platform_notification_entity_type_v2"),
        CheckConstraint(
            "length(btrim(source_event_id)) BETWEEN 1 AND 128 AND length(btrim(source_entity_id)) BETWEEN 1 AND 128",
            name="ck_ttl_platform_notification_source_id_v2",
        ),
        CheckConstraint("severity IN ('INFO','LOW','MEDIUM','HIGH','CRITICAL')", name="ck_ttl_platform_notification_severity_v2"),
        CheckConstraint("length(btrim(title_text)) BETWEEN 1 AND 160", name="ck_ttl_platform_notification_title_v2"),
        CheckConstraint("length(btrim(summary_text)) BETWEEN 1 AND 1000", name="ck_ttl_platform_notification_summary_v2"),
        CheckConstraint("recipient_state IN ('UNREAD','READ','ARCHIVED')", name="ck_ttl_platform_notification_state_v2"),
        CheckConstraint(
            "(recipient_state='UNREAD' AND read_at IS NULL AND archived_at IS NULL) OR "
            "(recipient_state='READ' AND read_at IS NOT NULL AND archived_at IS NULL) OR "
            "(recipient_state='ARCHIVED' AND archived_at IS NOT NULL)",
            name="ck_ttl_platform_notification_state_timestamps_v2",
        ),
        Index(
            "ix_ttl_platform_notifications_recipient_created_v2",
            "recipient_user_id", text("created_at DESC"),
        ),
        Index(
            "ix_ttl_platform_notifications_recipient_unread_v2",
            "recipient_user_id", text("created_at DESC"),
            postgresql_where=text("recipient_state='UNREAD'"),
        ),
    )

    notification_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    source_domain = Column(String(64), nullable=False, server_default=text("'feedback_centre'"))
    source_event_id = Column(String(128), nullable=False)
    source_event_type = Column(String(120), nullable=False, server_default=text("'FEEDBACK_SUBMITTED'"))
    source_entity_type = Column(String(96), nullable=False, server_default=text("'feedback_item'"))
    source_entity_id = Column(String(128), nullable=False)
    severity = Column(String(16), nullable=False, server_default=text("'INFO'"))
    title_text = Column(String(160), nullable=False)
    summary_text = Column(String(1000), nullable=False)
    recipient_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    recipient_state = Column(String(16), nullable=False, server_default=text("'UNREAD'"))
    occurred_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    read_at = Column(DateTime(timezone=True), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)
