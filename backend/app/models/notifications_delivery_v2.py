from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID

from app.core.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class NotificationInboxItemV2(Base):
    """Recipient-specific notification copy; never the source event of truth."""

    __tablename__ = "ttl_notifications_inbox_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "notification_id",
            name="uq_ttl_notifications_inbox_workspace_id_v2",
        ),
        UniqueConstraint(
            "workspace_id", "receipt_id", "recipient_user_id",
            name="uq_ttl_notifications_inbox_recipient_event_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "receipt_id"],
            ["ttl_notification_event_receipts_v2.workspace_id", "ttl_notification_event_receipts_v2.receipt_id"],
            name="fk_ttl_notifications_inbox_receipt_v2",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["receipt_id"],
            ["ttl_notification_event_receipts_v2.receipt_id"],
            name="fk_ttl_notifications_inbox_receipt_global_v2",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "recipient_user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            name="fk_ttl_notifications_inbox_membership_v2",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["recipient_user_id"],
            ["users.id"],
            name="fk_ttl_notifications_inbox_recipient_user_v2",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(scope_kind='WORKSPACE' AND workspace_id IS NOT NULL AND template_key='workspace_notice_v1') OR "
            "(scope_kind='PLATFORM' AND workspace_id IS NULL AND template_key='platform_notice_v1')",
            name="ck_ttl_notifications_inbox_scope_template_v2",
        ),
        CheckConstraint("length(btrim(title_text)) BETWEEN 1 AND 160 AND title_text !~ '[[:cntrl:]]'", name="ck_ttl_notifications_inbox_title_v2"),
        CheckConstraint("length(btrim(summary_text)) BETWEEN 1 AND 1000", name="ck_ttl_notifications_inbox_summary_v2"),
        CheckConstraint("recipient_state IN ('UNREAD','READ','ARCHIVED')", name="ck_ttl_notifications_inbox_state_v2"),
        CheckConstraint(
            "(recipient_state='UNREAD' AND read_at IS NULL AND archived_at IS NULL) OR "
            "(recipient_state='READ' AND read_at IS NOT NULL AND archived_at IS NULL) OR "
            "(recipient_state='ARCHIVED' AND archived_at IS NOT NULL)",
            name="ck_ttl_notifications_inbox_state_timestamps_v2",
        ),
        Index(
            "ix_ttl_notifications_inbox_recipient_created_v2",
            "workspace_id", "recipient_user_id", text("created_at DESC"),
        ),
        Index(
            "ix_ttl_notifications_inbox_workspace_receipt_v2",
            "workspace_id", "receipt_id",
        ),
        Index(
            "uq_ttl_notifications_inbox_platform_recipient_v2",
            "receipt_id", "recipient_user_id",
            unique=True,
            postgresql_where=text("scope_kind='PLATFORM'"),
        ),
        Index(
            "ix_ttl_notifications_inbox_platform_recipient_created_v2",
            "recipient_user_id", text("created_at DESC"),
            postgresql_where=text("scope_kind='PLATFORM' AND in_app_visible=true"),
        ),
    )

    notification_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"), nullable=False)
    scope_kind = Column(String(16), nullable=False, server_default=text("'WORKSPACE'"))
    workspace_id = Column(Integer, nullable=True)
    receipt_id = Column(UUID(as_uuid=True), nullable=False)
    recipient_user_id = Column(Integer, nullable=False)
    template_key = Column(String(64), nullable=False, server_default=text("'workspace_notice_v1'"))
    title_text = Column(String(160), nullable=False)
    summary_text = Column(Text, nullable=False)
    in_app_visible = Column(Boolean, nullable=False, server_default=text("true"))
    recipient_state = Column(String(16), nullable=False, server_default=text("'UNREAD'"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow)
    read_at = Column(DateTime(timezone=True), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow, onupdate=func.now())


class NotificationDeliveryOutboxV2(Base):
    """Durable email delivery command. The dispatcher has no direct table grant."""

    __tablename__ = "ttl_notification_delivery_outbox_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "delivery_id",
            name="uq_ttl_notification_delivery_outbox_workspace_id_v2",
        ),
        UniqueConstraint(
            "workspace_id", "notification_id", "channel",
            name="uq_ttl_notification_delivery_outbox_channel_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "notification_id"],
            ["ttl_notifications_inbox_v2.workspace_id", "ttl_notifications_inbox_v2.notification_id"],
            name="fk_ttl_notification_delivery_outbox_inbox_v2",
            ondelete="CASCADE",
        ),
        CheckConstraint("channel = 'EMAIL'", name="ck_ttl_notification_delivery_channel_v2"),
        CheckConstraint("provider = 'RESEND'", name="ck_ttl_notification_delivery_provider_v2"),
        CheckConstraint(
            "delivery_status IN ('PENDING','PROCESSING','RETRY_SCHEDULED','ACCEPTED_BY_PROVIDER','FAILED_FINAL','SUPPRESSED')",
            name="ck_ttl_notification_delivery_status_v2",
        ),
        CheckConstraint("attempt_count >= 0 AND attempt_count <= 12", name="ck_ttl_notification_delivery_attempt_count_v2"),
        CheckConstraint("max_attempts BETWEEN 1 AND 12", name="ck_ttl_notification_delivery_max_attempts_v2"),
        CheckConstraint("attempt_count <= max_attempts", name="ck_ttl_notification_delivery_attempt_count_max_v2"),
        CheckConstraint("provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599", name="ck_ttl_notification_delivery_status_code_v2"),
        CheckConstraint("provider_delivery_status IS NULL OR provider_delivery_status IN ('DELIVERED','DELIVERY_DELAYED','BOUNCED','COMPLAINED','SUPPRESSED')", name="ck_ttl_notification_provider_delivery_status_v2"),
        CheckConstraint("provider_message_id IS NULL OR provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'", name="ck_ttl_notification_delivery_provider_message_v2"),
        CheckConstraint("last_error_type IS NULL OR last_error_type ~ '^[a-z0-9_]{1,80}$'", name="ck_ttl_notification_delivery_error_type_v2"),
        CheckConstraint(
            "(delivery_status='PROCESSING' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR "
            "(delivery_status<>'PROCESSING' AND lease_owner IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_ttl_notification_delivery_lease_state_v2",
        ),
        CheckConstraint(
            "(delivery_status='ACCEPTED_BY_PROVIDER' AND accepted_at IS NOT NULL) OR "
            "(delivery_status<>'ACCEPTED_BY_PROVIDER' AND accepted_at IS NULL)",
            name="ck_ttl_notification_delivery_accepted_state_v2",
        ),
        CheckConstraint(
            "(delivery_status='SUPPRESSED' AND suppression_reason IS NOT NULL) OR "
            "(delivery_status<>'SUPPRESSED' AND suppression_reason IS NULL)",
            name="ck_ttl_notification_delivery_suppression_state_v2",
        ),
        CheckConstraint(
            "suppression_reason IS NULL OR suppression_reason IN ('WORKSPACE_NOTIFICATIONS_DISABLED','WORKSPACE_EMAIL_DISABLED','RECIPIENT_EMAIL_DISABLED','RECIPIENT_EMAIL_UNVERIFIED','RECIPIENT_MEMBERSHIP_INACTIVE','RECIPIENT_EMAIL_SUPPRESSED')",
            name="ck_ttl_notification_delivery_suppression_v2",
        ),
        Index(
            "ix_ttl_notification_delivery_queue_v2",
            "delivery_status", "next_attempt_at", "created_at",
            postgresql_where=text("delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')"),
        ),
        Index(
            "ix_ttl_notification_delivery_lease_v2",
            "lease_expires_at",
            postgresql_where=text("delivery_status='PROCESSING'"),
        ),
    )

    delivery_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    notification_id = Column(UUID(as_uuid=True), nullable=False)
    channel = Column(String(16), nullable=False, server_default=text("'EMAIL'"))
    provider = Column(String(24), nullable=False, server_default=text("'RESEND'"))
    delivery_status = Column(String(32), nullable=False, server_default=text("'PENDING'"))
    attempt_count = Column(SmallInteger, nullable=False, server_default=text("0"))
    max_attempts = Column(SmallInteger, nullable=False, server_default=text("8"))
    next_attempt_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    lease_owner = Column(String(120), nullable=True)
    lease_token = Column(UUID(as_uuid=True), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    provider_message_id = Column(String(128), nullable=True)
    provider_status_code = Column(Integer, nullable=True)
    provider_delivery_status = Column(String(24), nullable=True)
    provider_delivery_event_at = Column(DateTime(timezone=True), nullable=True)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    last_error_type = Column(String(80), nullable=True)
    suppression_reason = Column(String(48), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow, onupdate=func.now())


class NotificationDeliveryAttemptV2(Base):
    """Auditable single provider attempt; no recipient address or raw provider payload."""

    __tablename__ = "ttl_notification_delivery_attempts_v2"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "attempt_id",
            name="uq_ttl_notification_delivery_attempt_workspace_id_v2",
        ),
        UniqueConstraint(
            "workspace_id", "delivery_id", "attempt_number",
            name="uq_ttl_notification_delivery_attempt_number_v2",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "delivery_id"],
            ["ttl_notification_delivery_outbox_v2.workspace_id", "ttl_notification_delivery_outbox_v2.delivery_id"],
            name="fk_ttl_notification_delivery_attempt_outbox_v2",
            ondelete="CASCADE",
        ),
        CheckConstraint("attempt_number BETWEEN 1 AND 12", name="ck_ttl_notification_delivery_attempt_number_v2"),
        CheckConstraint("provider = 'RESEND'", name="ck_ttl_notification_delivery_attempt_provider_v2"),
        CheckConstraint(
            "attempt_status IN ('STARTED','ACCEPTED_BY_PROVIDER','RETRYABLE_FAILURE','PERMANENT_FAILURE','ABANDONED')",
            name="ck_ttl_notification_delivery_attempt_status_v2",
        ),
        CheckConstraint("worker_id ~ '^[A-Za-z0-9._:-]{1,120}$'", name="ck_ttl_notification_delivery_attempt_worker_v2"),
        CheckConstraint("provider_message_id IS NULL OR provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'", name="ck_ttl_notification_delivery_attempt_provider_message_v2"),
        CheckConstraint("error_type IS NULL OR error_type ~ '^[a-z0-9_]{1,80}$'", name="ck_ttl_notification_delivery_attempt_error_type_v2"),
        CheckConstraint("provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599", name="ck_ttl_notification_delivery_attempt_status_code_v2"),
        CheckConstraint(
            "(attempt_status='STARTED' AND completed_at IS NULL) OR "
            "(attempt_status<>'STARTED' AND completed_at IS NOT NULL)",
            name="ck_ttl_notification_delivery_attempt_completion_v2",
        ),
        Index(
            "ix_ttl_notification_delivery_attempts_delivery_v2",
            "workspace_id", "delivery_id", "attempt_number",
        ),
    )

    attempt_id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"), nullable=False)
    workspace_id = Column(Integer, nullable=False)
    delivery_id = Column(UUID(as_uuid=True), nullable=False)
    attempt_number = Column(SmallInteger, nullable=False)
    lease_token = Column(UUID(as_uuid=True), nullable=False)
    worker_id = Column(String(120), nullable=False)
    provider = Column(String(24), nullable=False, server_default=text("'RESEND'"))
    attempt_status = Column(String(32), nullable=False, server_default=text("'STARTED'"))
    provider_message_id = Column(String(128), nullable=True)
    provider_status_code = Column(Integer, nullable=True)
    error_type = Column(String(80), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), default=_utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)
