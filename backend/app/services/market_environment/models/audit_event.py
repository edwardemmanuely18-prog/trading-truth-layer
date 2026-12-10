from datetime import datetime, timezone
from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, BigInteger, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.types import JSON
from sqlalchemy.orm import validates
from sqlalchemy.dialects.postgresql import JSONB
from app.core.db import Base
from app.core.audit_sanitization import sanitize_audit_text, sanitize_audit_value

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")
def utcnow(): return datetime.now(timezone.utc)

class MarketEnvironmentAuditEvent(Base):
    __tablename__ = "market_environment_audit_events"
    __table_args__ = (
        CheckConstraint(
            "(provenance_scope = 'WORKSPACE' AND workspace_id IS NOT NULL) "
            "OR (provenance_scope IN ('PLATFORM','LEGACY_UNCLASSIFIED') AND workspace_id IS NULL)",
            name="ck_market_environment_audit_events_provenance_scope",
        ),
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=True, index=True)
    provenance_scope = Column(String(24), nullable=False, server_default=text("'WORKSPACE'"), index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    entity_type = Column(String(64), nullable=False)
    entity_id = Column(String(64), nullable=False, index=True)
    event_payload = Column(JSON_DOCUMENT, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    @validates("provenance_scope")
    def _validate_application_provenance_scope(self, key, value):
        scope = str(value or "").strip().upper()
        if scope not in {"WORKSPACE", "PLATFORM"}:
            raise ValueError("Application audit writes may use WORKSPACE or PLATFORM provenance only")
        current_workspace = self.__dict__.get("workspace_id")
        workspace_was_supplied = self.__dict__.get("_c27_workspace_id_seen", False)
        if scope == "PLATFORM" and workspace_was_supplied and current_workspace is not None:
            raise ValueError("PLATFORM provenance requires workspace_id to be NULL")
        if scope == "WORKSPACE" and workspace_was_supplied and current_workspace is None:
            raise ValueError("WORKSPACE provenance requires a non-NULL workspace_id")
        return scope

    @validates("workspace_id")
    def _validate_application_workspace_scope(self, key, value):
        self.__dict__["_c27_workspace_id_seen"] = True
        scope = self.__dict__.get("provenance_scope")
        if value is None and scope == "WORKSPACE":
            raise ValueError("WORKSPACE provenance requires a non-NULL workspace_id")
        if value is not None:
            try:
                normalized = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("workspace_id must be a positive integer") from exc
            if normalized <= 0:
                raise ValueError("workspace_id must be a positive integer")
            if scope == "PLATFORM":
                raise ValueError("PLATFORM provenance requires workspace_id to be NULL")
            return normalized
        return value

    @validates("event_type", "entity_type", "entity_id")
    def _sanitize_audit_identifiers(self, key, value):
        return sanitize_audit_text(value)

    @validates("event_payload")
    def _sanitize_audit_payload(self, key, value):
        return sanitize_audit_value(value)
