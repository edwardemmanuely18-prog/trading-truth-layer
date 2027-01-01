from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
)

from app.core.db import Base


class WorkspacePreferences(Base):
    __tablename__ = "workspace_preferences"

    id = Column(
        Integer,
        primary_key=True,
        index=True,
    )

    workspace_id = Column(
        Integer,
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )

    timezone = Column(
        String,
        nullable=False,
        default="UTC",
    )

    language = Column(
        String,
        nullable=False,
        default="English",
    )

    currency = Column(
        String,
        nullable=False,
        default="USD",
    )

    date_format = Column(
        String,
        nullable=False,
        default="YYYY-MM-DD",
    )

    auto_refresh = Column(
        Boolean,
        nullable=False,
        default=True,
    )

    auto_save = Column(
        Boolean,
        nullable=False,
        default=True,
    )

    # Workspace-level Public Trust ceilings; every external release defaults closed.
    ptl_public_profile_publication_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    ptl_public_report_publication_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    ptl_recipient_file_distribution_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    ptl_public_artifact_verification_enabled = Column(Boolean, nullable=False, default=False, server_default="false")

    created_at = Column(
        DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )