from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, text

from app.core.db import Base


class WorkspacePublicTrustPreferencesV2(Base):
    """Workspace-scoped, fail-closed publication and verification preferences."""

    __tablename__ = "workspace_public_trust_preferences_v2"

    workspace_id = Column(
        Integer,
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        primary_key=True,
    )
    public_profile_publication = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    public_reports_and_certificates = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    registered_recipient_file_distribution = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    public_artifact_verification = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    version = Column(Integer, nullable=False, default=0, server_default=text("0"))
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
