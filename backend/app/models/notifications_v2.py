from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class NotificationEventReceiptV2(Base):
    """Immutable event receipt with an explicit WORKSPACE or PLATFORM audience.

    The source domain remains the source of truth. The receipt supplies
    idempotency and an immutable event projection for recipient inbox copies.
    """

    __tablename__ = "ttl_notification_event_receipts_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "source_domain", "source_event_id",
            name="uq_ttl_notification_event_receipt_idempotency_v2",
        ),
        UniqueConstraint(
            "workspace_id", "receipt_id",
            name="uq_ttl_notification_event_receipt_workspace_id_v2",
        ),
        CheckConstraint("schema_version >= 1", name="ck_ttl_notification_event_schema_version_v2"),
        CheckConstraint("scope_kind IN ('WORKSPACE','PLATFORM')", name="ck_ttl_notification_event_scope_kind_v2"),
        CheckConstraint(
            "source_domain ~ '^[a-z][a-z0-9_]{0,63}$'",
            name="ck_ttl_notification_event_source_domain_v2",
        ),
        CheckConstraint(
            "source_event_type ~ '^[A-Z][A-Z0-9_.-]{0,119}$'",
            name="ck_ttl_notification_event_type_v2",
        ),
        CheckConstraint(
            "source_entity_type ~ '^[a-z][a-z0-9_.-]{0,95}$'",
            name="ck_ttl_notification_event_entity_type_v2",
        ),
        CheckConstraint(
            "length(btrim(source_event_id)) BETWEEN 1 AND 128",
            name="ck_ttl_notification_event_source_event_id_v2",
        ),
        CheckConstraint(
            "length(btrim(source_entity_id)) BETWEEN 1 AND 128",
            name="ck_ttl_notification_event_source_entity_id_v2",
        ),
        CheckConstraint(
            "(scope_kind='WORKSPACE' AND workspace_id IS NOT NULL AND visibility_class='WORKSPACE_INTERNAL') OR "
            "(scope_kind='PLATFORM' AND workspace_id IS NULL AND visibility_class='PLATFORM_INTERNAL')",
            name="ck_ttl_notification_event_visibility_v2",
        ),
        CheckConstraint(
            "severity IS NULL OR severity IN ('INFO','LOW','MEDIUM','HIGH','CRITICAL')",
            name="ck_ttl_notification_event_severity_v2",
        ),
        CheckConstraint(
            "(actor_kind IS NULL AND actor_id IS NULL) OR "
            "(actor_kind IN ('INTERNAL_USER','SYSTEM','SERVICE') AND actor_id IS NOT NULL AND length(btrim(actor_id)) BETWEEN 1 AND 128)",
            name="ck_ttl_notification_event_actor_pair_v2",
        ),
        CheckConstraint(
            "jsonb_typeof(safe_context_json) = 'object' AND octet_length(safe_context_json::text) <= 16384",
            name="ck_ttl_notification_event_safe_context_v2",
        ),
        CheckConstraint(
            "payload_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_ttl_notification_event_payload_sha256_v2",
        ),
        Index(
            "uq_ttl_notification_event_receipt_platform_idempotency_v2",
            "source_domain", "source_event_id",
            unique=True,
            postgresql_where=text("scope_kind='PLATFORM'"),
        ),
        Index(
            "ix_ttl_notification_event_receipts_workspace_received_v2",
            "workspace_id", "received_at",
        ),
        Index(
            "ix_ttl_notification_event_receipts_workspace_source_type_v2",
            "workspace_id", "source_domain", "source_event_type", "occurred_at",
        ),
    )

    receipt_id = Column(
        UUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"), nullable=False,
    )
    scope_kind = Column(String(16), nullable=False, server_default=text("'WORKSPACE'"))
    workspace_id = Column(
        Integer, ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True,
    )
    source_domain = Column(String(64), nullable=False)
    source_event_id = Column(String(128), nullable=False)
    schema_version = Column(Integer, nullable=False)
    source_event_type = Column(String(120), nullable=False)
    source_entity_type = Column(String(96), nullable=False)
    source_entity_id = Column(String(128), nullable=False)
    occurred_at = Column(DateTime(timezone=True), nullable=False)
    actor_kind = Column(String(24), nullable=True)
    actor_id = Column(String(128), nullable=True)
    severity = Column(String(16), nullable=True)
    visibility_class = Column(
        String(32), nullable=False, server_default=text("'WORKSPACE_INTERNAL'"),
    )
    correlation_id = Column(String(128), nullable=True)
    causation_id = Column(String(128), nullable=True)
    safe_context_json = Column(
        JSONB, nullable=False, default=dict,
        server_default=text("'{}'::jsonb"),
    )
    payload_sha256 = Column(String(64), nullable=False)
    received_at = Column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), default=_utcnow,
    )


class WorkspaceNotificationPolicyV2(Base):
    """Workspace-wide channel ceiling; recipient preferences may further restrict it."""

    __tablename__ = "ttl_workspace_notification_policies_v2"
    __table_args__ = (
        CheckConstraint("policy_version >= 1", name="ck_ttl_workspace_notification_policy_version_v2"),
    )

    workspace_id = Column(
        Integer, ForeignKey("workspaces.id", ondelete="CASCADE"),
        primary_key=True, nullable=False,
    )
    notifications_enabled = Column(Boolean, nullable=False, server_default=text("true"), default=True)
    in_app_enabled = Column(Boolean, nullable=False, server_default=text("true"), default=True)
    # Email requires both workspace authorization and explicit recipient opt-in.
    email_enabled = Column(Boolean, nullable=False, server_default=text("false"), default=False)
    policy_version = Column(Integer, nullable=False, server_default=text("1"), default=1)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow, onupdate=func.now())


class UserNotificationPreferenceV2(Base):
    """A member's own per-workspace channel restrictions."""

    __tablename__ = "ttl_user_notification_preferences_v2"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            name="fk_ttl_user_notification_preference_membership_v2",
            ondelete="CASCADE",
        ),
        CheckConstraint("preference_version >= 1", name="ck_ttl_user_notification_preference_version_v2"),
        Index(
            "ix_ttl_user_notification_preferences_user_workspace_v2",
            "user_id", "workspace_id",
        ),
    )

    workspace_id = Column(Integer, primary_key=True, nullable=False)
    user_id = Column(Integer, primary_key=True, nullable=False)
    in_app_enabled = Column(Boolean, nullable=False, server_default=text("true"), default=True)
    # Email is disabled until the member explicitly opts in; workspace policy may also disable it.
    email_enabled = Column(Boolean, nullable=False, server_default=text("false"), default=False)
    preference_version = Column(Integer, nullable=False, server_default=text("1"), default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow, onupdate=func.now())
