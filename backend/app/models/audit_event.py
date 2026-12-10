from sqlalchemy import (
    CheckConstraint, Column, Integer, String, Text, DateTime, text,
    and_, column, or_,
)
from sqlalchemy.orm import validates
import re
from sqlalchemy.sql import func

from app.core.db import Base
from app.core.audit_sanitization import sanitize_audit_json_text, sanitize_audit_text


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            or_(
                and_(
                    column("provenance_scope") == "WORKSPACE",
                    column("workspace_id").is_not(None),
                    column("workspace_id").regexp_match(r"^[1-9][0-9]*$"),
                ),
                and_(
                    column("provenance_scope") == "ACCOUNT_SECURITY",
                    column("workspace_id").is_(None),
                    column("entity_type") == "security",
                ),
                and_(
                    column("provenance_scope").in_(("PLATFORM", "LEGACY_UNCLASSIFIED")),
                    column("workspace_id").is_(None),
                ),
            ),
            name="ck_audit_events_provenance_scope",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String, nullable=False, index=True)
    entity_type = Column(String, nullable=False, index=True)
    entity_id = Column(String, nullable=False, index=True)

    actor_id = Column(String, nullable=True, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    provenance_scope = Column(String(24), nullable=False, server_default=text("'WORKSPACE'"), index=True)

    old_state = Column(Text, nullable=True)
    new_state = Column(Text, nullable=True)
    metadata_json = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    @validates("provenance_scope")
    def _validate_application_provenance_scope(self, key, value):
        scope = str(value or "").strip().upper()
        if scope not in {"WORKSPACE", "PLATFORM", "ACCOUNT_SECURITY"}:
            raise ValueError(
                "Application audit writes may use WORKSPACE, PLATFORM, or ACCOUNT_SECURITY provenance only"
            )
        current_workspace = self.__dict__.get("workspace_id")
        workspace_was_supplied = self.__dict__.get("_c27_workspace_id_seen", False)
        if scope in {"PLATFORM", "ACCOUNT_SECURITY"} and workspace_was_supplied and current_workspace is not None:
            raise ValueError(f"{scope} provenance requires workspace_id to be NULL")
        if scope == "WORKSPACE" and workspace_was_supplied and current_workspace is None:
            raise ValueError("WORKSPACE provenance requires a non-empty workspace_id")
        return scope

    @validates("workspace_id")
    def _validate_application_workspace_scope(self, key, value):
        self.__dict__["_c27_workspace_id_seen"] = True
        scope = self.__dict__.get("provenance_scope")
        if value is None and scope == "WORKSPACE":
            raise ValueError("WORKSPACE provenance requires a non-empty workspace_id")
        if value is not None:
            normalized = str(value).strip()
            if not re.fullmatch(r"[1-9][0-9]*", normalized):
                raise ValueError("workspace_id must be a positive numeric identifier")
            if scope in {"PLATFORM", "ACCOUNT_SECURITY"}:
                raise ValueError(f"{scope} provenance requires workspace_id to be NULL")
            return normalized
        return value

    @validates("event_type", "entity_type", "entity_id", "actor_id")
    def _sanitize_audit_identifiers(self, key, value):
        return sanitize_audit_text(value)

    @validates("old_state", "new_state", "metadata_json")
    def _sanitize_audit_documents(self, key, value):
        return sanitize_audit_json_text(value)
